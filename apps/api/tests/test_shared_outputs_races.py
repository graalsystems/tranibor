# SPDX-License-Identifier: Apache-2.0
"""What happens at the same instant around a shared work item's output (S95-11, ADR 0295 §14), on PostgreSQL:
each request is its own session and transaction, all in flight together, through the routes.

- The file of a copy is deleted with a refused request only when no committed revision names it: two versions
  of one output that hold the same bytes are one object of the store.
- A copy's head is held once and whole (`FOR UPDATE`), never weakly first: `held_by_the_lookup` runs the same
  races with a lookup that takes the weaker lock an erasure waits for (S95-08), under which two transactions
  that then ask for the whole row wait for each other.
- A copy being made and the erasure of its work item's artifacts happen one after the other, in either order,
  and no copy is left.

PostgreSQL only (`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`): SQLite writes one transaction at a time.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from tranibor_adapters.fakes import FakeObjectStore

from .conftest import SUITE_ON_POSTGRES
from .kits.person_artifacts import DECK, _revisions, _rows
from .kits.shared_outputs import (
    API,
    OTHER,
    OWNER,
    READER,
    V1,
    V2,
    Enter,
    Ticket,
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

pytestmark = pytest.mark.skipif(
    not SUITE_ON_POSTGRES,
    reason="concurrent transactions and row locks: PostgreSQL only (TRANIBOR_TEST_SUITE_ON_POSTGRES)",
)

#: How many times a race whose order is the scheduler's is run.
ROUNDS = 8
READERS = [READER, *(f"reader{n}@northwind.dev" for n in range(5))]


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


@pytest.fixture
async def enter(client: AsyncClient, admin: str) -> AsyncIterator[Enter]:
    async with AsyncExitStack() as stack:

        async def entered(email: str, **shape: Any) -> AsyncClient:
            return await stack.enter_async_context(person(client, email, **shape))

        yield entered


@pytest.fixture
async def ticket(client: AsyncClient, project: dict[str, Any]) -> Ticket:
    return await a_ticket(project)


@pytest.fixture(params=["the lookup", "held_by_the_lookup"])
def lookup(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The lookup of a head by its name, and the same one taking FOR KEY SHARE when it is not asked to hold
    the row whole."""
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.services import person_artifacts

    if request.param == "the lookup":
        return
    named = person_artifacts._named

    async def held(session: Any, owner: str, origin: str, name: str, **how: Any) -> Any:
        if not how.get("lock"):
            await session.execute(
                select(ArtifactHead.id)
                .where(
                    ArtifactHead.owner_user_id == owner,
                    ArtifactHead.origin == origin,
                    ArtifactHead.name == name,
                )
                .with_for_update(read=True, key_share=True)
            )
        return await named(session, owner, origin, name, **how)

    monkeypatch.setattr(person_artifacts, "_named", held)


def _copied(store: FakeObjectStore) -> set[str]:
    return {key for key in store.objects if "/people/" in key}


async def _every_file_is_there(store: FakeObjectStore) -> None:
    """The objects of the copies are exactly those a revision names."""
    from tranibor_api.db.models import ArtifactRecord

    rows = [row for row in await _rows(ArtifactRecord) if row.head_id is not None and row.storage_key]
    assert {row.storage_key for row in rows} == _copied(store)


async def _waiting() -> None:
    """Until a session of the application waits for a lock, or three seconds: a code that takes no lock waits
    for nothing, and what the test then finds says so."""
    from tranibor_api.db.session import session_scope

    for _ in range(150):
        async with session_scope(orgs="*") as session:
            waiting = await session.execute(
                text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'")
            )
            if waiting.scalar_one():
                return
        await asyncio.sleep(0.02)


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
@pytest.mark.usefixtures("lookup")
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
@pytest.mark.usefixtures("lookup")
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


async def _ticket_rows(ticket: Ticket) -> list[Any]:
    from tranibor_api.db.models import ArtifactRecord

    return sorted(await _rows(ArtifactRecord, work_item_id=ticket.id), key=lambda row: row.version)
