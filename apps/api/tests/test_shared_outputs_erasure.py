# SPDX-License-Identifier: Apache-2.0
"""The copies people hold of work items' outputs go with the erasures of ADR 0133 §6 (S95-11 with S95-08,
ADR 0295 §12 and §14), through the erasures' own doors.

- By user: every copy the person holds in the organisation, whichever of its assistants is asked, since a
  copy belongs to none; what names them on other people's copies; someone removed from the organisation too.
- By subject: every copy of the outputs of the task runs whose reads were about the subject, whoever holds it.
- The retention: a copy is never an orphan, and goes thirty days after its owner left the organisation.

Each scene is played on SQLite (or on whatever the suite runs on) and again on a real PostgreSQL under
row-level security, as the non-superuser role.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from tranibor_core import utcnow
from tranibor_core.domain import aware

from .conftest import without_postgres
from .kits.assistant_data import Refusing, _discussion_artifact, _heads, _journaled, plugin_copy
from .kits.assistant_install import ORG
from .kits.assistant_memory import ISIN, SUBJECT, _assistant, _open
from .kits.on_postgres import on_postgres  # noqa: F401 - a fixture, used by name
from .kits.person_artifacts import DECK, _ids, _revisions, _rows, _write
from .kits.shared_outputs import (
    API,
    KEY,
    OTHER,
    OUTSIDE,
    OWNER,
    READER,
    TITLE,
    V1,
    V2,
    Enter,
    Ticket,
    a_task,
    a_ticket,
    copies,
    file_output,
    output,
    person,
    reads_it,
    reads_nothing,
    shared,
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_knowledge_rights import _checkout

ADMIN = "admin@northwind.dev"
INVEST = f"{API}/me/assistants/northwind/investment-assistant"
SECOND = f"{API}/me/assistants/northwind/second-assistant"
ERASURE = f"{ORG}/assistants/investment-assistant/erasure"


@pytest.fixture(autouse=True)
def store() -> Iterator[Refusing]:
    from tranibor_api.object_store import use_object_store

    fake = Refusing()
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


async def _second_assistant() -> None:
    """Another assistant of the organisation, with the manifest of the first."""
    from tranibor_api.db.models import AssistantInstallation
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        first = (await session.execute(select(AssistantInstallation))).scalar_one()
        same = ("org_id", "plugin", "plugin_version", "manifest_digest", "assistant_name", "status")
        session.add(AssistantInstallation(slug="second-assistant", **{n: getattr(first, n) for n in same}))


async def _purged(days: int = 0) -> dict[str, int]:
    """One pass of the retention, so many days from now."""
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.assistant_retention import purge_once

    async with session_scope(orgs=ALL_ORGS) as session:
        return await purge_once(session, utcnow() + timedelta(days=days))


async def _a_week_on() -> None:
    """The retention's pass over what people who left had shared, more than a week from now."""
    from tranibor_api.services.artifact_grants import settle_departures

    await settle_departures(utcnow() + timedelta(days=8))


async def _removed(client: AsyncClient, email: str, project: str | None = None) -> None:
    """An administrator ends the person's role in the organisation, or in one project of it."""
    at = {"project": project} if project else {}
    gone = await client.delete(f"{ORG}/members/{(await _ids(email))[1]}", params=at)
    assert gone.status_code == 204, gone.text


async def _back(client: AsyncClient, email: str) -> None:
    added = await client.post(f"{ORG}/members", json={"email": email, "role": "viewer"})
    assert added.status_code == 201, added.text


async def _dates(head: str, **columns: datetime | None) -> None:
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        written = {"updated_at": ArtifactHead.updated_at, **columns}
        await session.execute(update(ArtifactHead).where(ArtifactHead.id == head).values(**written))


async def _the_copy(head: str) -> Any:
    from tranibor_api.db.models import ArtifactHead

    (row,) = await _rows(ArtifactHead, id=head)
    return row


async def _tickets_rows(ticket: Ticket) -> int:
    from tranibor_api.db.models import ArtifactRecord

    return len(await _rows(ArtifactRecord, work_item_id=ticket.id))


async def _what_the_log_says(*actions: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog

    return [row for row in await _rows(AuditLog) if row.action in actions]


def _names_no_ticket(rows: list[Any]) -> None:
    said = json.dumps([[row.target_id, row.payload] for row in rows])
    for secret in (KEY, TITLE, "HERONLEDGER", "TASK-", ISIN):
        assert secret not in said, secret


# ───────────────────────── by user ─────────────────────────


async def _erased_with_their_owner(
    client: AsyncClient, enter: Enter, project: dict[str, Any], store: Refusing
) -> None:
    """The owner has two assistants. The first wrote `notes` for them; from a ticket of a project they copied
    `report` (a text) and `deck` (a file), shared with a reader who does not read the ticket. A colleague
    copied the same report and shared it with the owner alone, who read it. The owner asks the SECOND."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactRead

    installation = await _assistant(client)
    await _second_assistant()
    await _checkout(client)
    ticket = await a_ticket(project)
    owner, colleague = await enter(OWNER), await enter(OTHER)
    reader = await enter(READER, **OUTSIDE)
    await output(ticket, V1)
    await output(ticket, V2)
    await file_output(ticket, store)
    notes = await _discussion_artifact(store, await _open(installation, OWNER), b"%PDF-notes", name="notes")
    report = await shared(owner, ticket, READER, "report", version=1)
    deck = await shared(owner, ticket, READER, "deck")
    theirs = await shared(colleague, ticket, OWNER, "report", version=1)
    await reads_it(owner, theirs, V1)
    assert (await reader.get(f"{API}/artifacts/{deck}/versions/1/content")).content == DECK

    # A store that refuses one copy's bytes: no row goes, of any copy.
    store.refused = deck
    refused = await owner.delete(SECOND)
    assert refused.status_code == 502, refused.text
    assert await _heads() == sorted([notes, report, deck, theirs])
    assert (await reader.get(f"{API}/artifacts/{report}/versions/1/content")).text == V1

    store.refused = None
    gone = await owner.delete(SECOND)
    assert gone.status_code == 200, gone.text
    counted = {name: n for name, n in gone.json()["others"].items() if name.startswith("artifact")}
    assert counted == {
        "artifacts": 0,
        "artifact_copies": 2,
        "artifact_revisions": 2,
        "artifact_files": 1,
        "artifact_grants": 2,
        "artifact_grants_received": 1,
        "artifact_reads": 1,
        "artifact_records": 0,
        "artifact_records_pseudonymised": 0,
    }

    # The copies are gone with their bytes, and their readers read nothing.
    assert await _heads() == sorted([notes, theirs]), "what the first assistant wrote is the first one's"
    assert [key for key in store.objects if deck in key or report in key] == []
    for head in (report, deck):
        await reads_nothing(reader, head)
        assert (await owner.get(f"{API}/artifacts/{head}")).status_code == 404
    # The colleague's copy is whole, read by nobody else any more; the ticket keeps what is its own.
    assert (await colleague.get(f"{API}/artifacts/{theirs}/versions/1/content")).text == V1
    assert (await owner.get(f"{API}/artifacts/{theirs}")).status_code == 404
    assert await _rows(ArtifactGrant) == [] and await _rows(ArtifactRead) == []
    assert await _tickets_rows(ticket) == 3

    (journaled,) = await _what_the_log_says("assistant.erasure.by_user")
    assert journaled.payload["others"]["artifact_copies"] == 2
    erased = await _what_the_log_says("artifact.erase")
    assert sorted(row.target_id for row in erased) == sorted([report, deck])
    unshared = await _what_the_log_says("artifact.unshare")
    assert [(row.target_id, row.payload["reason"]) for row in unshared] == [(theirs, "reader_erased")]
    _names_no_ticket([journaled, *erased, *unshared])

    # The first assistant then finds what it wrote, and no copy a second time.
    again = (await owner.delete(INVEST)).json()["others"]
    assert (again["artifacts"], again["artifact_copies"]) == (1, 0)
    assert await _heads() == [theirs]


async def test_the_erasure_by_user_takes_the_copies_whichever_assistant_is_asked(
    client: AsyncClient, upstream: Upstream, offline: Path, enter: Enter, project: Any, store: Refusing
) -> None:
    await _erased_with_their_owner(client, enter, project, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_erasure_by_user_takes_the_copies_under_row_level_security(
    client: AsyncClient, upstream: Upstream, offline: Path, enter: Enter, project: Any, store: Refusing
) -> None:
    await _erased_with_their_owner(client, enter, project, store)


async def _erased_after_they_left(
    client: AsyncClient, enter: Enter, project: dict[str, Any], store: Refusing
) -> None:
    """A copy is all the person left in the organisation: they are not a stranger to it, and it goes."""
    await _assistant(client)
    ticket = await a_ticket(project)
    owner, reader = await enter(OWNER), await enter(READER)
    await file_output(ticket, store)
    copy = await shared(owner, ticket, READER, "deck")
    assert (await client.delete(f"{ORG}/members/{(await _ids(OWNER))[1]}")).status_code == 204
    assert (await reader.get(f"{API}/artifacts/{copy}")).status_code == 200, "held for a week"
    assert (await owner.delete(f"{API}/artifacts/{copy}")).status_code == 404, "their own door is closed"
    assert await _heads() == [copy]

    store.refused = copy
    assert (await owner.delete(INVEST)).status_code == 502
    assert await _heads() == [copy]
    store.refused = None
    gone = await owner.delete(INVEST)
    assert gone.status_code == 200, gone.text
    counted = gone.json()["others"]
    assert (counted["artifacts"], counted["artifact_copies"], counted["artifact_files"]) == (0, 1, 1)
    assert await _heads() == [] and [key for key in store.objects if copy in key] == []
    again = await owner.delete(INVEST)
    assert again.status_code == 403, "nothing of theirs is held: the answer a stranger gets"


async def test_someone_removed_from_the_organisation_erases_the_copies_they_left(
    client: AsyncClient, upstream: Upstream, offline: Path, enter: Enter, project: Any, store: Refusing
) -> None:
    await _erased_after_they_left(client, enter, project, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_someone_removed_from_the_organisation_erases_the_copies_under_row_level_security(
    client: AsyncClient, upstream: Upstream, offline: Path, enter: Enter, project: Any, store: Refusing
) -> None:
    await _erased_after_they_left(client, enter, project, store)


# ───────────────────────── the retention ─────────────────────────


async def _left_with_no_assistant(
    client: AsyncClient, enter: Enter, project: dict[str, Any], store: Refusing
) -> None:
    """No assistant is installed, so that no erasure by user can be asked: the owner of `deck` and `report`
    is removed from the organisation, and keeps a role in a project of it. Both copies were written long
    before. Their readers read them for a week, then they are shared with nobody; they stay for thirty days
    from the removal; then the retention
    takes both, one at a time when the store refuses the other. It leaves the colleague's, and `notes`, which
    an assistant wrote for the owner and nobody else has."""
    ticket = await a_ticket(project)
    # A departed member's space is erased after its own window (ADR 0348 §10, S105-09); kept longer here, so
    # that this pass is the shared copies' alone.
    kept = await client.put(f"{ORG}/space-policy", json={"frozen_retention_days": 90})
    assert kept.status_code == 200, kept.text
    owner, colleague = await enter(OWNER), await enter(OTHER)
    reader = await enter(READER)
    await output(ticket)
    await file_output(ticket, store)
    left = [await shared(owner, ticket, READER, name) for name in ("report", "deck")]
    stays = await shared(colleague, ticket, READER, "deck")
    notes, _ = await _write(store, OWNER, "conv-1", "notes", content="# Notes\n")
    await _dates(notes, kept_at=utcnow())
    long_ago = utcnow() - timedelta(days=200)
    for head in left:
        await _dates(head, updated_at=long_ago, created_at=long_ago)
    added = await client.post(
        f"{ORG}/members", json={"email": OWNER, "role": "contributor", "project_slug": project["slug"]}
    )
    assert added.status_code == 201, added.text
    assert (await _purged(60))["left_copies"] == 0, "their owners are members"

    await _removed(client, OWNER)
    await _a_week_on()
    for head in left:
        await reads_nothing(reader, head)
        row = await _the_copy(head)
        assert row.published_version is None and aware(row.updated_at) == long_ago, "no write of the artifact"
    for days in (0, 1, 29):
        assert (await _purged(days))["left_copies"] == 0, days
    # A role in a project that ends meanwhile starts nothing again.
    since = [(await _the_copy(head)).owner_left_at for head in left]
    await _removed(client, OWNER, project["slug"])
    assert [(await _the_copy(head)).owner_left_at for head in left] == since and None not in since

    store.refused = left[1]
    assert (await _purged(31))["left_copies"] == 1
    assert await _heads() == sorted([left[1], stays, notes]), "the refused one is whole"
    store.refused = None
    assert (await _purged(31))["left_copies"] == 1
    assert await _heads() == sorted([stays, notes])
    assert (await colleague.get(f"{API}/artifacts/{stays}/versions/1/content")).content == DECK
    assert len([key for key in store.objects if "/people/" in key]) == 1
    erased = await _what_the_log_says("artifact.erase")
    assert sorted(row.target_id for row in erased) == sorted(left)
    assert {(row.actor_kind, row.payload["why"]) for row in erased} == {("system", "retention")}
    _names_no_ticket(erased)
    assert await _tickets_rows(ticket) == 2


async def test_the_retention_erases_the_copies_of_someone_who_left(
    client: AsyncClient, enter: Enter, project: Any, store: Refusing
) -> None:
    await _left_with_no_assistant(client, enter, project, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_retention_erases_the_copies_of_someone_who_left_under_row_level_security(
    client: AsyncClient, enter: Enter, project: Any, store: Refusing
) -> None:
    await _left_with_no_assistant(client, enter, project, store)


async def _left_and_back(client: AsyncClient, enter: Enter, project: dict[str, Any], store: Refusing) -> None:
    """A membership that ended by mistake. Back after twenty days, past the week its sharing was held, the
    owner finds their copy, published to nobody, and shares it again. The twenty days do not count when they
    leave a second time."""
    ticket = await a_ticket(project)
    owner, reader = await enter(OWNER), await enter(READER)
    await output(ticket)
    copy = await shared(owner, ticket)
    await _removed(client, OWNER)
    await _dates(copy, owner_left_at=utcnow() - timedelta(days=20))
    await _a_week_on()
    assert (await _purged())["left_copies"] == 0
    await _back(client, OWNER)

    found = (await owner.get(f"{API}/me/artifacts")).json()["items"]
    assert [(item["id"], item["published_version"]) for item in found] == [(copy, None)]
    await reads_nothing(reader, copy)
    assert await shared(owner, ticket) == copy
    await reads_it(reader, copy, V1)

    # Gone again before any pass: the delay runs from this second time.
    await _removed(client, OWNER)
    assert (await _purged(15))["left_copies"] == 0
    # Back, and a pass meanwhile: the date is forgotten, and a membership that then ends on a path that says
    # nothing to the artifacts waits its whole delay from the first pass that sees it.
    await _dates(copy, owner_left_at=utcnow() - timedelta(days=20))
    await _back(client, OWNER)
    assert (await _purged(60))["left_copies"] == 0, "a member, whatever the date says"
    assert (await _the_copy(copy)).owner_left_at is None
    await enter(OWNER, org_role=None)
    for days, gone in ((15, 0), (44, 0), (46, 1)):
        assert (await _purged(days))["left_copies"] == gone, days
    assert await _heads() == []


async def test_someone_back_within_the_delay_finds_their_copies(
    client: AsyncClient, enter: Enter, project: Any, store: Refusing
) -> None:
    await _left_and_back(client, enter, project, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_someone_back_within_the_delay_finds_their_copies_under_row_level_security(
    client: AsyncClient, enter: Enter, project: Any, store: Refusing
) -> None:
    await _left_and_back(client, enter, project, store)


async def test_a_member_is_never_purged_though_the_pass_has_not_forgotten_their_date(
    enter: Enter, project: dict[str, Any], store: Refusing
) -> None:
    """A pass changes a bounded number of copies: one it did not come to still says when its owner had left,
    and its owner is back."""
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.person_artifacts import purge_left_copies

    ticket = await a_ticket(project)
    owner = await enter(OWNER)
    await enter(READER)
    for name in ("one", "two"):
        await output(ticket, name=name)
        await _dates(await shared(owner, ticket, READER, name), owner_left_at=utcnow() - timedelta(days=90))
    async with session_scope(orgs=ALL_ORGS) as session:
        assert await purge_left_copies(session, lambda: store, utcnow(), batch=1) == 0
    assert len(await _heads()) == 2


async def test_a_copy_is_never_an_orphan(enter: Enter, project: dict[str, Any], store: Refusing) -> None:
    """No discussion wrote a copy. Its having none is no reason to erase it, however old it is and even were
    it not marked as kept."""
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.person_artifacts import ORPHAN_AFTER_DAYS

    ticket = await a_ticket(project)
    owner, reader = await enter(OWNER), await enter(READER)
    await output(ticket)
    copy = await shared(owner, ticket)
    long_ago = utcnow() - timedelta(days=ORPHAN_AFTER_DAYS + 1)
    async with session_scope(orgs="*") as session:
        aged = update(ArtifactHead).where(ArtifactHead.id == copy)
        await session.execute(aged.values(kept_at=None, updated_at=long_ago))
    done = await _purged()
    assert (done["orphan_artifacts"], done["left_copies"]) == (0, 0)
    await reads_it(reader, copy, V1)


# ───────────────────────── by subject ─────────────────────────


async def _given_to(head: str, email: str) -> None:
    """The copy is this person's: whose it is does not decide whether a subject's content stays in it."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead
    from tranibor_api.db.session import session_scope

    user_id = (await _ids(email))[1]
    async with session_scope(orgs="*") as session:
        of = {ArtifactHead: ArtifactHead.id, ArtifactGrant: ArtifactGrant.head_id}
        for model, column in of.items():
            await session.execute(update(model).where(column == head).values(owner_user_id=user_id))


async def _erased_with_the_subject(client: AsyncClient, enter: Enter, store: Refusing) -> None:
    """Two tasks of the administrator's: one read about the subject, the other about another. Of the first
    they share `report` in two versions and `deck`, which a colleague now holds; of the second, `report`."""
    installation = await _assistant(client)
    await enter(OTHER)
    reader = await enter(READER)
    about = await a_task(ADMIN, installation, "TASK-about")
    other = await a_task(ADMIN, installation, "TASK-other")
    for ticket in (about, other):
        await output(ticket, V1)
    await output(about, V2)
    await file_output(about, store)
    for task, subject in (("TASK-about", ISIN), ("TASK-other", "ISIN-OTHER")):
        await _journaled(installation, ADMIN, None, subject, utcnow(), task=task)
    report = await shared(client, about, READER, "report", version=1)
    later = await client.post(f"{API}/artifacts/{report}/publish", json={"source_version": 2})
    assert later.status_code == 200, later.text
    deck = await shared(client, about, READER, "deck")
    await _given_to(deck, OTHER)
    stays = await shared(client, other, READER, "report")

    asked = await client.post(ERASURE, json={"subject": SUBJECT, "mode": "export"})
    assert asked.status_code == 200, asked.text
    assert asked.json()["person_artifact_revisions"] == 3 and "MARMOTFALCON" not in json.dumps(
        {k: v for k, v in asked.json().items() if k != "task_artifacts"}
    )

    # The store refuses the colleague's copy: nothing goes, not even the task's own rows.
    store.refused = deck
    refused = await client.post(ERASURE, json={"subject": SUBJECT, "mode": "erase"})
    assert refused.status_code == 502, refused.text
    assert await _heads() == sorted([report, deck, stays]) and await _tickets_rows(about) == 3

    store.refused = None
    erased = await client.post(ERASURE, json={"subject": SUBJECT, "mode": "erase"})
    assert erased.status_code == 200, erased.text
    said = erased.json()
    assert (said["person_artifact_revisions_erased"], said["person_artifacts_erased"]) == (3, 2)
    assert said["task_artifacts_erased"] == 3, "the task's own, counted apart"
    assert await _heads() == [stays] and store.objects == {}
    for head in (report, deck):
        await reads_nothing(reader, head, 1, 2)
    assert (await reader.get(f"{API}/artifacts/{stays}/versions/1/content")).text == V1

    rows = await _what_the_log_says("artifact.erase")
    assert sorted(row.target_id for row in rows) == sorted([report, deck])
    assert {row.payload["why"] for row in rows} == {"erasure by subject"}
    assert not any("name" in row.payload for row in rows), "an output's name may hold the subject's"
    assert {row.actor_id for row in rows} == {(await _ids(ADMIN))[1]}
    _names_no_ticket([*rows, *await _what_the_log_says("assistant.erase.by_subject")])


async def test_the_erasure_by_subject_takes_every_copy_of_what_was_written_about_it(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _erased_with_the_subject(client, enter, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_erasure_by_subject_takes_every_copy_under_row_level_security(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _erased_with_the_subject(client, enter, store)


@pytest.mark.parametrize("why", ["erased", "erasure by subject"])
async def test_a_copy_that_loses_a_version_is_called_by_the_outputs_name(
    enter: Enter, project: dict[str, Any], store: Refusing, why: str
) -> None:
    """A head that loses revisions keeps no title an erased one may have given it (S95-08): a copy has none to
    lose, at any version, and goes on being called by the output's name, by its owner and its readers."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    ticket = await a_ticket(project)
    owner, reader = await enter(OWNER), await enter(READER)
    await output(ticket, V1)
    await output(ticket, V2)
    copy = await shared(owner, ticket, READER, "report", version=1)
    assert (
        await owner.post(f"{API}/artifacts/{copy}/publish", json={"source_version": 2})
    ).status_code == 200
    async with session_scope(orgs="*") as session:
        gone = await person_artifacts.erase_copies(
            session, store, revisions=[(ticket.id, "report", 1)], why=why
        )
        assert (gone.heads, gone.revisions) == (0, 1)
    (head,) = await copies()
    said = (head.title, head.layout, head.published_title, head.published_layout)
    assert said == (None, None, None, None) and head.name == "report"
    mine = (await owner.get(f"{API}/artifacts/{copy}")).json()
    assert (mine["name"], mine["title"], mine["published_version"]) == ("report", None, 2)
    theirs = (await reader.get(f"{API}/artifacts/{copy}")).json()
    assert (theirs["title"], theirs["published_version"]) == ("report", 2)
    assert [row.source_version for row in await _revisions(copy)] == [2]
    (row,) = await _what_the_log_says("artifact.erase")
    assert row.payload.get("name") == ("report" if why == "erased" else None)
    _names_no_ticket([row])
