# SPDX-License-Identifier: Apache-2.0
"""What happens at the same instant around a shared work item's output (S95-11, ADR 0295 §14), on PostgreSQL:
each request is its own session and transaction, all in flight together, through the routes.

- The file of a copy is deleted with a refused request only when no committed revision names it: two versions
  of one output that hold the same bytes are one object of the store.
- A copy's head is held once and whole (`FOR UPDATE`), never weakly first, as the lookup of a discussion's
  head is (`FOR KEY SHARE`, S95-08): two transactions that both held it weakly and then asked for the whole
  row would wait for each other.
- A copy being made and the erasure of its work item's artifacts happen one after the other, in either order,
  and no copy is left.
- One order everywhere: the work items, then every head at once and by id, then what hangs from them. So the
  erasures by user and by subject, the end of a membership, the retention, the deletion of a discussion and
  the shares and publications in flight wait for each other and never both ways.

PostgreSQL only (`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`): SQLite writes one transaction at a time.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_core import utcnow

from .conftest import SUITE_ON_POSTGRES
from .kits.assistant_data import _conversation, _discussion_artifact, _heads, _journaled, plugin_copy
from .kits.assistant_install import ORG
from .kits.assistant_memory import ISIN, SUBJECT, _assistant, _open
from .kits.person_artifacts import DECK, _ids, _revisions, _rows
from .kits.shared_outputs import (
    API,
    OTHER,
    OWNER,
    READER,
    V1,
    V2,
    Enter,
    Ticket,
    a_task,
    a_ticket,
    copies,
    file_output,
    mark,
    output,
    person,
    restricted_base,
    share,
    shared,
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401

pytestmark = pytest.mark.skipif(
    not SUITE_ON_POSTGRES,
    reason="concurrent transactions and row locks: PostgreSQL only (TRANIBOR_TEST_SUITE_ON_POSTGRES)",
)

#: How many times a race whose order is the scheduler's is run.
ROUNDS = 8
ADMIN = "admin@northwind.dev"
INVEST = f"{API}/me/assistants/northwind/investment-assistant"
ERASURE = f"{ORG}/assistants/investment-assistant/erasure"
READERS = [READER, *(f"reader{n}@northwind.dev" for n in range(5))]


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


@pytest.fixture
def offline(tmp_path: Path) -> Iterator[Path]:
    """The manifest lists `by_subject` besides `by_user`."""
    yield from plugin_copy(tmp_path, "by_user, by_subject")


@pytest.fixture
async def enter(client: AsyncClient, admin: str) -> AsyncIterator[Enter]:
    async with AsyncExitStack() as stack:

        async def entered(email: str, **shape: Any) -> AsyncClient:
            return await stack.enter_async_context(person(client, email, **shape))

        yield entered


@pytest.fixture
async def ticket(client: AsyncClient, project: dict[str, Any]) -> Ticket:
    return await a_ticket(project)


def _copied(store: FakeObjectStore) -> set[str]:
    return {key for key in store.objects if "/people/" in key}


async def _every_file_is_there(store: FakeObjectStore) -> None:
    """The objects of the copies are exactly those a revision names."""
    from tranibor_api.db.models import ArtifactRecord

    rows = [row for row in await _rows(ArtifactRecord) if row.head_id is not None and row.storage_key]
    assert {row.storage_key for row in rows} == _copied(store)


async def _waiting() -> bool:
    """Until another session of this database waits for a lock, or three seconds. `True` when one did: a code
    that takes no lock waits for nothing, and a test that needs the wait asserts it.

    Only this database's sessions count: the workers of a parallel run share one server, a database each, and
    a lock wait of another worker must not stand for this test's (#3311)."""
    from tranibor_api.db.session import session_scope

    for _ in range(150):
        async with session_scope(orgs="*") as session:
            waiting = await session.execute(text(_LOCK_WAITS))
            if waiting.scalar_one():
                return True
        await asyncio.sleep(0.02)
    return False


_LOCK_WAITS = (
    "SELECT count(*) FROM pg_stat_activity "
    "WHERE wait_event_type = 'Lock' AND datname = current_database() AND pid <> pg_backend_pid()"
)


async def test_a_lock_wait_of_another_database_is_not_this_tests_wait(client: AsyncClient) -> None:
    """Two sessions of the server's maintenance database, one waiting for the other's advisory lock: the wait
    is on the server and not in this database, so `_waiting` does not see it, and counts the same wait when
    it is here."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import create_async_engine
    from tranibor_api.db.session import session_scope
    from tranibor_testkit.api import APP_PASSWORD, APP_ROLE

    async with session_scope(orgs="*") as session:
        ours = (await session.execute(text("SELECT current_database()"))).scalar_one()
    url = make_url(os.environ["TRANIBOR_TEST_DATABASE_URL"])
    for database, seen in (("postgres", False), (ours, True)):
        # As the application's own role: a session sees the waits of its own role's sessions only.
        engine = create_async_engine(url.set(database=database, username=APP_ROLE, password=APP_PASSWORD))
        try:
            async with engine.connect() as holder, engine.connect() as waiter:
                await holder.execute(text("SELECT pg_advisory_lock(3311)"))
                blocked = asyncio.create_task(waiter.execute(text("SELECT pg_advisory_lock(3311)")))
                try:
                    assert await _waiting() is seen, database
                finally:
                    await holder.execute(text("SELECT pg_advisory_unlock(3311)"))
                    await blocked
                    await waiter.execute(text("SELECT pg_advisory_unlock(3311)"))
        finally:
            await engine.dispose()


# ───────────────────────── the file of a copy ─────────────────────────


async def test_two_first_shares_of_two_versions_of_the_same_bytes_keep_the_file(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """Versions 1 and 3 say the same thing: one of the two shares publishes, the other is refused, and what
    was published is read."""
    owner = await enter(OWNER)
    reader, other = await enter(READER), await enter(OTHER)
    for n in range(ROUNDS):
        name = f"deck{n}"
        data = DECK + name.encode()
        for content in (data, data + b" changed", data):
            await file_output(ticket, store, content, name=name)
        answers = await asyncio.gather(
            share(owner, ticket, READER, name, version=1), share(owner, ticket, OTHER, name, version=3)
        )
        assert sorted(each.status_code for each in answers) == [201, 409], [each.text for each in answers]
        refused = next(each for each in answers if each.status_code == 409)
        assert refused.json()["code"] == "already_published"
        who = reader if answers[0].status_code == 201 else other
        (copy,) = [each for each in await copies() if each.name == name]
        read = await who.get(f"{API}/artifacts/{copy.id}/versions/{copy.published_version}/content")
        assert (read.status_code, read.content) == (200, data), (n, read.text[:200])
    await _every_file_is_there(store)


async def test_a_refused_request_leaves_the_file_another_one_has_published_since(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A publication refused after it wrote the file holds nothing any more: another one that publishes the
    same bytes before the first cleans up after itself keeps them."""
    from tranibor_api.errors import conflict
    from tranibor_api.services import artifact_grants, person_artifacts

    owner, reader = await enter(OWNER), await enter(READER)
    for content in (DECK, DECK + b"2", DECK, DECK + b"2"):
        await file_output(ticket, store, content)
    head = await shared(owner, ticket, READER, "deck", version=1)
    publish, forget_bytes = artifact_grants.publish, person_artifacts.forget_bytes

    async def refused(*_: Any, **__: Any) -> bool:
        monkeypatch.setattr(artifact_grants, "publish", publish)
        raise conflict("too late")

    async def after_another(*args: Any) -> None:
        monkeypatch.setattr(person_artifacts, "forget_bytes", forget_bytes)
        second = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 4})
        assert second.status_code == 200, second.text
        await forget_bytes(*args)

    monkeypatch.setattr(artifact_grants, "publish", refused)
    monkeypatch.setattr(person_artifacts, "forget_bytes", after_another)
    first = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 2})
    assert first.status_code == 409, first.text
    read = await reader.get(f"{API}/artifacts/{head}/versions/2/content")
    assert (read.status_code, read.content) == (200, DECK + b"2"), read.text[:200]
    await _every_file_is_there(store)


async def test_the_deletion_of_a_refused_file_is_waited_for_by_the_next_one(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other order: a publication of the same bytes that comes while the refused one deletes them writes
    them after, and not before."""
    from tranibor_api.errors import conflict
    from tranibor_api.services import artifact_grants

    owner, reader = await enter(OWNER), await enter(READER)
    for content in (DECK, DECK + b"2", DECK, DECK + b"2"):
        await file_output(ticket, store, content)
    head = await shared(owner, ticket, READER, "deck", version=1)
    publish, delete = artifact_grants.publish, store.delete
    second: list[asyncio.Task[Any]] = []

    async def refused(*_: Any, **__: Any) -> bool:
        monkeypatch.setattr(artifact_grants, "publish", publish)
        raise conflict("too late")

    async def slowly(key: str) -> None:
        second.append(
            asyncio.create_task(owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 4}))
        )
        await _waiting()
        await delete(key)

    monkeypatch.setattr(artifact_grants, "publish", refused)
    monkeypatch.setattr(store, "delete", slowly)
    first = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 2})
    assert first.status_code == 409, first.text
    assert (await second[0]).status_code == 200
    read = await reader.get(f"{API}/artifacts/{head}/versions/2/content")
    assert (read.status_code, read.content) == (200, DECK + b"2"), read.text[:200]
    await _every_file_is_there(store)


# ───────────────────────── one lock, taken once ─────────────────────────


@pytest.mark.parametrize("kind", ["text", "file"])
async def test_several_first_shares_at_once_make_one_copy_each_reader_reads(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, kind: str
) -> None:
    owner = await enter(OWNER)
    readers = [await enter(email) for email in READERS]
    for n in range(ROUNDS // 2):
        name = f"out{n}"
        if kind == "file":
            await file_output(ticket, store, DECK + name.encode(), name=name)
        else:
            await output(ticket, f"# {name}\n", name=name)
        answers = await asyncio.gather(*(share(owner, ticket, email, name) for email in READERS))
        assert [each.status_code for each in answers] == [201] * len(READERS), [e.text for e in answers]
        (copy,) = [each for each in await copies() if each.name == name]
        assert [row.version for row in await _revisions(copy.id)] == [1]
        expected = DECK + name.encode() if kind == "file" else f"# {name}\n".encode()
        for reader in readers:
            read = await reader.get(f"{API}/artifacts/{copy.id}/versions/1/content")
            assert (read.status_code, read.content) == (200, expected)
    await _every_file_is_there(store)


@pytest.mark.parametrize("kind", ["text", "file"])
async def test_several_publications_at_once_each_copy_their_version(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, kind: str
) -> None:
    """Versions 2 to 7 published together, one content out of two the same: a copy each, the last one to
    commit is read, and every file is there."""
    owner, reader = await enter(OWNER), await enter(READER)
    contents = [DECK + str(n % 2).encode() for n in range(7)]
    for content in contents:
        if kind == "file":
            await file_output(ticket, store, content, name="out")
        else:
            await output(ticket, content.decode("latin-1"), name="out")
    numbers = [row.version for row in await _ticket_rows(ticket)]
    head = await shared(owner, ticket, READER, "out", version=1)
    answers = await asyncio.gather(
        *(owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": n}) for n in numbers[1:])
    )
    assert {each.status_code for each in answers} == {200}, [each.text[:200] for each in answers]
    rows = await _revisions(head)
    assert len(numbers) == 7 == len(rows)
    assert [row.version for row in rows] == list(range(1, 8))
    assert sorted(row.source_version for row in rows) == numbers
    (copy,) = await copies()
    read = await reader.get(f"{API}/artifacts/{head}/versions/{copy.published_version}/content")
    source = next(row.source_version for row in rows if row.version == copy.published_version)
    of_the_ticket = await owner.get(ticket.url(f"out@{source}", "/content"))
    assert read.status_code == 200 == of_the_ticket.status_code
    assert read.content == of_the_ticket.content
    await _every_file_is_there(store)


# ───────────────────────── a copy and the erasure of what it copies ─────────────────────────


async def _erase(
    ticket: Ticket, *, held: asyncio.Event | None = None, done: asyncio.Event | None = None
) -> None:
    """The erasure of the work item's artifacts, as an erasure by user or by subject runs it; `done` is set
    once everything is deleted, and the transaction ends when `held` is."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.task_erasure import _delete_artifacts

    async with session_scope(orgs="*") as session:
        await _delete_artifacts(session, [ticket.id])
        if done is not None:
            done.set()
        if held is not None:
            await held.wait()


@pytest.mark.parametrize("kind", ["text", "file"])
async def test_a_first_share_that_comes_during_the_erasure_finds_nothing_to_copy(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, kind: str
) -> None:
    """The share has read that the output exists when the erasure takes it: it waits, and is answered 404."""
    owner = await enter(OWNER)
    await enter(READER)
    await (file_output(ticket, store, name="out") if kind == "file" else output(ticket, name="out"))
    release, erased = asyncio.Event(), asyncio.Event()
    erasing = asyncio.create_task(_erase(ticket, held=release, done=erased))
    await erased.wait()
    sharing = asyncio.create_task(share(owner, ticket, READER, "out"))
    await _waiting()
    release.set()
    await erasing
    answer = await sharing
    assert answer.status_code == 404, answer.text
    assert await copies() == [] and store.objects == {}


@pytest.mark.parametrize("kind", ["text", "file"])
async def test_an_erasure_that_comes_during_a_first_share_takes_the_copy(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """The copy is made and not committed when the erasure starts: it waits, and then sees the copy."""
    from tranibor_api.services import artifact_grants

    owner = await enter(OWNER)
    await enter(READER)
    await (file_output(ticket, store, name="out") if kind == "file" else output(ticket, name="out"))
    granted = artifact_grants.share
    erasing: list[asyncio.Task[None]] = []

    async def then_an_erasure(*args: Any, **how: Any) -> Any:
        answer = await granted(*args, **how)
        erasing.append(asyncio.create_task(_erase(ticket)))
        await _waiting()
        return answer

    monkeypatch.setattr(artifact_grants, "share", then_an_erasure)
    answer = await share(owner, ticket, READER, "out")
    assert answer.status_code == 201, answer.text
    await erasing[0]
    assert await copies() == [] and store.objects == {}


@pytest.mark.parametrize("kind", ["text", "file"])
async def test_a_publication_and_the_erasure_at_once_leave_no_copy(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, kind: str
) -> None:
    """A copy that exists gains a version while its work item's artifacts are erased, in whatever order."""
    owner, colleague = await enter(OWNER), await enter(OTHER)
    await enter(READER)
    for _ in range(ROUNDS):
        for end in ("1", "2"):
            if kind == "file":
                await file_output(ticket, store, DECK + end.encode(), name="out")
            else:
                await output(ticket, f"# {end}\n", name="out")
        versions = [row.version for row in await _ticket_rows(ticket)]
        head = await shared(owner, ticket, READER, "out", version=versions[0])
        answers = await asyncio.gather(
            owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": versions[1]}),
            share(colleague, ticket, READER, "out"),
            _erase(ticket),
        )
        # 409 `not_shared`: the erasure committed between two reads of the publication
        assert answers[0].status_code in (200, 404, 409), answers[0].text
        assert answers[0].status_code != 409 or answers[0].json()["code"] == "not_shared", answers[0].text
        assert answers[1].status_code in (201, 404), answers[1].text
        assert await copies() == [] and store.objects == {}


@pytest.mark.parametrize("moment", ["before its rows", "after its rows"])
async def test_the_erasure_of_one_version_sees_the_copy_its_owner_is_confirming(
    client: AsyncClient,
    enter: Enter,
    ticket: Ticket,
    store: FakeObjectStore,
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
) -> None:
    """The owner confirms a copy whose ticket was marked since, which writes the same version again as a
    restricted one, from the artifact's own route; the erasure of that version waits, and takes both
    revisions of it."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import artifact_grants, person_artifacts

    owner = await enter(OWNER)
    await enter(READER)
    await enter(OTHER)
    await output(ticket, V1, name="out")
    await output(ticket, V2, name="out")
    head = await shared(owner, ticket, READER, "out", version=1)
    for version in (2, 1):  # both are copied, and the first is read again
        published = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": version})
        assert published.status_code == 200, published.text
    await restricted_base(client, OWNER)
    await mark(ticket, "hr")
    granted, restated = artifact_grants.share, person_artifacts.restated
    erasing: list[asyncio.Task[None]] = []

    async def erase_version_1() -> None:
        async with session_scope(orgs="*") as session:
            wanted = [(ticket.id, "out", 1)]
            await person_artifacts.erase_copies(session, store, revisions=wanted, why="erased")

    async def then_an_erasure(*args: Any, **how: Any) -> Any:
        answer = await granted(*args, **how)
        erasing.append(asyncio.create_task(erase_version_1()))
        await _waiting()
        return answer

    async def after_an_erasure_started(*args: Any) -> Any:
        erasing.append(asyncio.create_task(erase_version_1()))
        await _waiting()
        return await restated(*args)

    if moment == "before its rows":  # the head is held, and is written twice after this
        monkeypatch.setattr(person_artifacts, "restated", after_an_erasure_started)
    else:
        monkeypatch.setattr(artifact_grants, "share", then_an_erasure)
    body = {"subject_type": "user", "subject": OTHER, "version": 1, "confirm_restricted": True}
    confirmed = await owner.post(f"{API}/artifacts/{head}/grants", json=body)
    assert confirmed.status_code == 201, confirmed.text
    await erasing[0]
    assert [row.source_version for row in await _revisions(head)] == [2]


async def test_a_gesture_that_waits_for_the_erasure_of_its_artifact_finds_none(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """One more reader, given while the artifact is being erased: 404 once it is gone, as a moment later."""
    owner = await enter(OWNER)
    await enter(READER)
    await enter(OTHER)
    await output(ticket, name="out")
    head = await shared(owner, ticket, READER, "out")
    release, erased = asyncio.Event(), asyncio.Event()
    erasing = asyncio.create_task(_erase(ticket, held=release, done=erased))
    await erased.wait()
    body = {"subject_type": "user", "subject": OTHER}
    giving = asyncio.create_task(owner.post(f"{API}/artifacts/{head}/grants", json=body))
    await _waiting()
    release.set()
    await erasing
    assert (await giving).status_code == 404, (await giving).text


# ───────────────────────── one order of the locks, erasures included ─────────────────────────


def _erase_by(client: AsyncClient, by: str) -> Any:
    """The erasure of the administrator's data, or of the subject's, through its own door."""
    if by == "user":
        return client.delete(INVEST)
    return client.post(ERASURE, json={"subject": SUBJECT, "mode": "erase"})


async def _a_task_about(installation: str, key: str, store: FakeObjectStore, kind: str) -> Ticket:
    """A task of the administrator whose run read about the subject, and its output `out` in two versions."""
    ticket = await a_task(ADMIN, installation, key)
    await _journaled(installation, ADMIN, None, ISIN, utcnow(), task=key)
    for end in ("1", "2"):
        if kind == "file":
            await file_output(ticket, store, DECK + end.encode(), name="out")
        else:
            await output(ticket, f"# {end}\n", name="out")
    return ticket


@pytest.mark.parametrize("by", ["user", "subject"])
async def test_an_erasure_holds_the_work_items_before_any_artifact(
    client: AsyncClient,
    upstream: Upstream,
    offline: Path,
    enter: Enter,
    store: FakeObjectStore,
    monkeypatch: pytest.MonkeyPatch,
    by: str,
) -> None:
    """A version is published the moment the erasure has its artifacts: the publication holds its work item
    and waits for the copy. An erasure that asked for the work item only now would wait for it in turn."""
    from tranibor_api.services import person_artifacts

    installation = await _assistant(client)
    await enter(READER)
    ticket = await _a_task_about(installation, "TASK-about", store, "file")
    head = await shared(client, ticket, READER, "out", version=1)
    lock_heads = person_artifacts.lock_heads
    publishing: list[asyncio.Task[Any]] = []

    async def then_a_publication(*args: Any) -> None:
        await lock_heads(*args)
        if not publishing:
            url = f"{API}/artifacts/{head}/publish"
            publishing.append(asyncio.create_task(client.post(url, json={"source_version": 2})))
            assert await _waiting(), "the publication was not blocked by the erasure"

    monkeypatch.setattr(person_artifacts, "lock_heads", then_a_publication)
    erased = await _erase_by(client, by)
    assert erased.status_code == 200, erased.text
    assert (await publishing[0]).status_code == 404, (await publishing[0]).text
    assert await copies() == [] and store.objects == {}


@pytest.mark.parametrize("by", ["user", "subject"])
@pytest.mark.parametrize("kind", ["text", "file"])
async def test_shares_and_publications_in_flight_during_an_erasure_leave_no_copy(
    client: AsyncClient,
    upstream: Upstream,
    offline: Path,
    enter: Enter,
    store: FakeObjectStore,
    by: str,
    kind: str,
) -> None:
    """Several first shares of a task's output, a publication of another, and the erasure, all at once."""
    installation = await _assistant(client)
    for email in READERS:
        await enter(email)
    for n in range(ROUNDS // 2):
        ticket = await _a_task_about(installation, f"TASK-{n}", store, kind)
        await output(ticket, "# one\n", name="other")
        await output(ticket, "# two\n", name="other")
        head = await shared(client, ticket, READER, "other", version=1)
        erased, published, *shares = await asyncio.gather(
            _erase_by(client, by),
            client.post(f"{API}/artifacts/{head}/publish", json={"source_version": 2}),
            *(share(client, ticket, email, "out") for email in READERS),
        )
        assert erased.status_code == 200, erased.text
        assert published.status_code in (200, 404, 409), published.text
        assert {each.status_code for each in shares} <= {201, 404}, [each.text[:200] for each in shares]
        assert await copies() == [] and store.objects == {}, n


async def test_an_erasure_by_subject_and_one_by_user_hold_their_artifacts_in_one_order(
    client: AsyncClient,
    upstream: Upstream,
    offline: Path,
    enter: Enter,
    store: FakeObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The subject's content is in a copy shared with the colleague and in what an assistant wrote for the
    colleague. The colleague is erased once the first erasure has taken the copies: it holds the artifact it
    wants next, unless the first one held both from its start."""
    from tranibor_api.services import person_artifacts

    installation = await _assistant(client)
    colleague = await enter(OTHER)
    ticket = await _a_task_about(installation, "TASK-about", store, "text")
    discussion = await _open(installation, OTHER)
    await _journaled(installation, OTHER, discussion, ISIN, utcnow())
    written = await _discussion_artifact(store, discussion, None, type_="markdown", content="# Notes\n")
    copy = await shared(client, ticket, OTHER, "out")
    assert written < copy, "ids follow time: the colleague's is held first"
    erase_copies = person_artifacts.erase_copies
    second: list[asyncio.Task[Any]] = []

    async def then_the_colleague(*args: Any, **how: Any) -> Any:
        gone = await erase_copies(*args, **how)
        if not second:
            second.append(asyncio.create_task(colleague.delete(INVEST)))
            await _waiting()
        return gone

    monkeypatch.setattr(person_artifacts, "erase_copies", then_the_colleague)
    erased = await _erase_by(client, "subject")
    assert erased.status_code == 200, erased.text
    assert (await second[0]).status_code == 200, (await second[0]).text
    assert await _heads() == []


async def test_the_end_of_a_membership_and_an_erasure_hold_their_artifacts_in_one_order(
    client: AsyncClient,
    upstream: Upstream,
    offline: Path,
    enter: Enter,
    ticket: Ticket,
    store: FakeObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The owner and the colleague share with each other; the colleague is removed from the organisation
    while the owner is erased. The removal ends two kinds of grants, the colleague's and those that name
    them: it holds the artifacts of both before it removes any."""
    from tranibor_api.services import artifact_grants

    await _assistant(client)
    owner, colleague = await enter(OWNER), await enter(OTHER)
    await output(ticket, name="out")
    mine = await shared(owner, ticket, OTHER, "out")
    theirs = await shared(colleague, ticket, OWNER, "out")
    assert mine < theirs, "ids follow time: the owner's is held first"
    forget = artifact_grants._forget
    erasing: list[asyncio.Task[Any]] = []

    async def then_an_erasure(*args: Any, **how: Any) -> int:
        gone = await forget(*args, **how)
        if not erasing:
            erasing.append(asyncio.create_task(owner.delete(INVEST)))
            await _waiting()
        return gone

    monkeypatch.setattr(artifact_grants, "_forget", then_an_erasure)
    removed = await client.delete(f"{ORG}/members/{(await _ids(OTHER))[1]}")
    assert removed.status_code == 204, removed.text
    assert (await erasing[0]).status_code == 200, (await erasing[0]).text
    assert await _heads() == [theirs]


async def test_the_end_of_a_copys_sharing_holds_its_work_item_first(
    client: AsyncClient,
    enter: Enter,
    ticket: Ticket,
    store: FakeObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pass that ends what someone who left had shared publishes the copy to nobody. It holds the work
    item before the copy, as an erasure of the work item's artifacts does: the two go one after the other."""
    from tranibor_api.services import person_artifacts
    from tranibor_api.services.artifact_grants import settle_departures

    owner = await enter(OWNER)
    await enter(READER)
    await output(ticket, name="out")
    await shared(owner, ticket, READER, "out")
    unpublish = person_artifacts.unpublish
    erasing: list[asyncio.Task[None]] = []

    async def then_an_erasure(*args: Any, **how: Any) -> dict[str, str]:
        names = await unpublish(*args, **how)
        erasing.append(asyncio.create_task(_erase(ticket)))
        await _waiting()
        return names

    removed = await client.delete(f"{ORG}/members/{(await _ids(OWNER))[1]}")
    assert removed.status_code == 204, removed.text
    monkeypatch.setattr(person_artifacts, "unpublish", then_an_erasure)
    assert await settle_departures(utcnow() + timedelta(days=8)) == 1
    await erasing[0]
    assert await copies() == []


async def test_a_copy_two_erasures_take_at_once_is_erased_and_audited_once(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its owner erases it while the artifacts of its work item are erased: the second finds none."""
    from tranibor_api.db.models import AuditLog

    owner = await enter(OWNER)
    await enter(READER)
    await file_output(ticket, store)
    head = await shared(owner, ticket, READER, "deck")
    delete = store.delete
    second: list[asyncio.Task[None]] = []

    async def then_another(key: str) -> None:
        if not second:
            second.append(asyncio.create_task(_erase(ticket)))
            await _waiting()
        await delete(key)

    monkeypatch.setattr(store, "delete", then_another)
    assert (await owner.delete(f"{API}/artifacts/{head}")).status_code == 204
    await second[0]
    assert [row.target_id for row in await _rows(AuditLog, action="artifact.erase")] == [head]
    assert await copies() == [] and store.objects == {}


async def test_the_retention_and_the_end_of_a_discussion_leave_the_shares_in_flight_alone(
    client: AsyncClient,
    upstream: Upstream,
    offline: Path,
    enter: Enter,
    ticket: Ticket,
    store: FakeObjectStore,
) -> None:
    """A copy belongs to no discussion: shared while a discussion of its owner's is deleted with what it wrote
    and while the retention passes, it is made, read, and left."""
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.assistant_retention import purge_once

    async def one_pass() -> dict[str, int]:
        async with session_scope(orgs=ALL_ORGS) as session:
            return await purge_once(session)

    installation = await _assistant(client)
    owner, reader = await enter(OWNER), await enter(READER)
    for n in range(ROUNDS // 2):
        name = f"out{n}"
        await file_output(ticket, store, DECK + name.encode(), name=name)
        discussion = await _open(installation, OWNER)
        await _discussion_artifact(store, discussion, b"%PDF-1", name=name)
        done, deleted, *shares = await asyncio.gather(
            one_pass(),
            owner.delete(f"{API}/me/conversations/{discussion}"),
            *(share(owner, ticket, email, name) for email in (READER, ADMIN)),
        )
        assert (done["orphan_artifacts"], done["left_copies"], deleted.status_code) == (0, 0, 204)
        assert [each.status_code for each in shares] == [201, 201], [each.text for each in shares]
        assert await _conversation(discussion) is None
        (copy,) = [each for each in await copies() if each.name == name]
        read = await reader.get(f"{API}/artifacts/{copy.id}/versions/1/content")
        assert (read.status_code, read.content) == (200, DECK + name.encode())
    assert len(await _heads()) == ROUNDS // 2, "the discussions' own went with them"


async def _ticket_rows(ticket: Ticket) -> list[Any]:
    from tranibor_api.db.models import ArtifactRecord

    return sorted(await _rows(ArtifactRecord, work_item_id=ticket.id), key=lambda row: row.version)
