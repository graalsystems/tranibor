# SPDX-License-Identifier: Apache-2.0
"""A person's artifacts are erased with them (S95-08, ADR 0295 §12; ADR 0133 §6).

Through the erasures' own doors, never a helper: `DELETE /me/assistants/{org}/{slug}` (by user),
`POST /orgs/{org}/assistants/{slug}/erasure` (by subject) and the retention's pass (`purge_once`).

By user: every artifact the installation's discussions wrote for the person goes, kept or not, shared or not,
the bytes first; their readers are answered 404; the grants that name them on other people's artifacts go,
and those artifacts stay whole. By subject: the revisions a discussion wrote once it had read about the
subject go, and what is left of their heads says what a reader then gets. An object store that refuses
deletes no row, and the erasure asked again finishes. The retention erases what belongs to nothing.

The two scenes are played on SQLite (or on whatever the suite runs on) and again on a real PostgreSQL under
row-level security, as the non-superuser role: the erased person's own session deletes nothing of another
person's, so the grants that name them go at the platform scope, and that is proven there.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AsyncExitStack
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_core import utcnow

from .conftest import without_postgres
from .kits import conversations
from .kits.artifact_records import records_turned
from .kits.assistant_data import (
    Refusing,
    _conversation,
    _discussion_artifact,
    _heads,
    _journaled,
    _resolved,
    plugin_copy,
)
from .kits.assistant_install import ORG
from .kits.assistant_memory import ISIN, SUBJECT, _assistant, _open
from .kits.on_postgres import on_postgres  # noqa: F401 - a fixture, used by name
from .kits.person_artifacts import _ids, _revisions, _rows
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_knowledge_rights import _as

API = "/api/v1"
ME = f"{API}/me/assistants/northwind/investment-assistant"
ERASURE = f"{ORG}/assistants/investment-assistant/erasure"
ADMIN = "admin@northwind.dev"
COLLEAGUE = "colleague@northwind.dev"
PLAN = "# Plan\n\nShip the QUOKKAHERON release in March.\n"
MEMO = "# Memo\n\nThe NARWHALFINCH budget is frozen.\n"
SECRETS = ("QUOKKAHERON", "NARWHALFINCH", "%PDF")

Enter = Callable[..., Awaitable[AsyncClient]]


@pytest.fixture
def store() -> Iterator[Refusing]:
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services import artifact_exports

    fake = Refusing()
    use_object_store(fake)
    artifact_exports.CACHE.clear()
    yield fake
    use_object_store(None)
    artifact_exports.CACHE.clear()


@pytest.fixture
def offline(tmp_path: Path) -> Iterator[Path]:
    """The manifest lists `by_subject` besides `by_user`."""
    yield from plugin_copy(tmp_path, "by_user, by_subject")


@pytest.fixture
async def enter(client: AsyncClient, admin: str) -> AsyncIterator[Enter]:
    """Signs a second person in for the length of the test, with exactly these memberships."""
    async with AsyncExitStack() as stack:

        async def entered(email: str, **shape: Any) -> AsyncClient:
            return await stack.enter_async_context(_as(client, email, **shape))

        yield entered


async def _user_id(email: str) -> str:
    return (await _ids(email))[1]


async def _kept(person: AsyncClient, *heads: str) -> None:
    for head in heads:
        kept = await person.put(f"{API}/artifacts/{head}/keep")
        assert kept.status_code == 200, kept.text


async def _shared(person: AsyncClient, head: str, subject_type: str = "org", **body: Any) -> None:
    shared = await person.post(f"{API}/artifacts/{head}/grants", json={"subject_type": subject_type, **body})
    assert shared.status_code == 201, shared.text


def _reads(head: str, version: int) -> list[str]:
    """Every route a reader reads the published version through."""
    return [
        f"/artifacts/{head}",
        f"/artifacts/{head}/versions/{version}",
        f"/artifacts/{head}/versions/{version}/content",
        f"/artifacts/{head}/versions/{version}/export?format=md",
    ]


async def _audited(action: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.ts))
        return list(found.scalars())


def _files(store: FakeObjectStore) -> list[str]:
    """The heads whose bytes the store holds, one entry per object."""
    return sorted(key.split("/")[5] for key in store.objects)


async def _written_at(head: str, moment: datetime, *, version: int | None = None) -> None:
    """Dates the head's revisions (or one of them), and its last write."""
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = update(ArtifactRecord).where(ArtifactRecord.head_id == head)
        if version is not None:
            rows = rows.where(ArtifactRecord.version == version)
        await session.execute(rows.values(created_at=moment))
        await session.execute(update(ArtifactHead).where(ArtifactHead.id == head).values(updated_at=moment))


# ───────────────────────── by user ─────────────────────────


async def _erased_with_their_owner(client: AsyncClient, enter: Enter, store: Refusing) -> None:
    """The administrator is erased from the installation. They own: `archive` (a file, kept, whose
    discussion they deleted long ago), `plan` (inline, kept), `deck` (a file in two versions, shared with the
    colleague and the organisation), `draft` (a file nobody kept) and `notes` (kept, written in a discussion
    of NO installation). The colleague owns `report` (shared with the administrator alone) and `memo`
    (shared with the administrator, a third member and the organisation). Each has read what
    was shared with them."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead, ArtifactRead

    installation = await _assistant(client)
    colleague = await enter(COLLEAGUE, org_role="contributor")
    await enter("third@northwind.dev", org_role="viewer")
    me, them = await _user_id(ADMIN), await _user_id(COLLEAGUE)
    third = await _user_id("third@northwind.dev")
    past, mine = await _open(installation), await _open(installation)
    theirs = await _open(installation, COLLEAGUE)
    elsewhere = await conversations._open("northwind", ADMIN)

    archive = await _discussion_artifact(store, past, b"%PDF-archive", name="archive")
    plan = await _discussion_artifact(store, mine, None, name="plan", type_="markdown", content=PLAN)
    deck = await _discussion_artifact(store, mine, b"%PDF-deck-1", name="deck")
    await _discussion_artifact(store, mine, b"%PDF-deck-2", name="deck")
    draft = await _discussion_artifact(store, mine, b"%PDF-draft", name="draft")
    notes = await _discussion_artifact(store, elsewhere, b"%PDF-notes", name="notes")
    report = await _discussion_artifact(store, theirs, b"%PDF-report", name="report")
    memo = await _discussion_artifact(store, theirs, None, name="memo", type_="markdown", content=MEMO)
    own = sorted([archive, plan, deck, draft])

    await _kept(client, archive, plan, notes)
    assert (await client.delete(f"{conversations.ME}/{past}")).status_code == 204
    await _shared(client, deck, "user", subject=them)
    await _shared(client, deck)
    await _shared(colleague, report, "user", subject=me)
    await _shared(colleague, memo, "user", subject=me)
    await _shared(colleague, memo, "user", subject=third)
    await _shared(colleague, memo)
    for path in _reads(deck, 2)[:3]:  # a file has no export: its fourth route answers 422 to anyone
        assert (await colleague.get(f"{API}{path}")).status_code == 200, path
    for head in (report, memo):
        assert (await client.get(f"{API}/artifacts/{head}")).status_code == 200
    assert sorted(h.installation_id or "" for h in await _rows(ArtifactHead)) == ["", *[installation] * 6]
    assert len(await _rows(ArtifactGrant)) == 6 and len(await _rows(ArtifactRead)) == 3

    # The store deletes the archive's bytes, then refuses the deck's: no row goes, of any artifact.
    store.refused = deck
    refused = await client.delete(ME)
    assert refused.status_code == 502, refused.text
    assert "nothing was erased" in refused.json()["detail"]
    assert await _heads() == sorted([*own, notes, report, memo]), "no row goes ahead of its bytes"
    assert archive not in _files(store) and len(await _revisions(archive)) == 1, "bytes gone, row whole"
    assert await _conversation(mine) is not None, "the discussion did not go either"
    assert len(await _rows(ArtifactGrant)) == 6 and len(await _rows(ArtifactRead)) == 3
    assert (await colleague.get(f"{API}/artifacts/{deck}/versions/2/content")).content == b"%PDF-deck-2"
    assert await _audited("artifact.erase") == [] and await _audited("assistant.erasure.by_user") == []

    # Asked again, it finishes: an object already gone is not an error.
    store.refused = None
    gone = await client.delete(ME)
    assert gone.status_code == 200, gone.text
    receipt = gone.json()
    assert receipt["conversations"] == 1
    assert {name: n for name, n in receipt["others"].items() if name.startswith("artifact")} == {
        "artifacts": 4,
        "artifact_copies": 0,
        "artifact_revisions": 5,
        "artifact_files": 4,
        "artifact_grants": 2,
        "artifact_grants_received": 2,
        "artifact_reads": 2,
        "artifact_records": 0,
        "artifact_records_pseudonymised": 0,
    }

    # Rows and bytes: theirs are gone, the colleague's are whole, and so is what no installation wrote.
    assert await _heads() == sorted([notes, report, memo])
    for head in own:
        assert await _revisions(head) == []
    assert _files(store) == sorted([notes, report])
    grants = sorted((g.head_id, g.subject_type, g.subject) for g in await _rows(ArtifactGrant))
    assert [g[:2] for g in grants] == [(memo, "org"), (memo, "user")] and grants[1][2] == third, (
        "their grants went, and the grants that named them"
    )
    assert await _rows(ArtifactRead) == [], "the reader's marks on theirs, and their own marks"

    # Their readers get 404 on every route, and the listings forget them.
    for path in _reads(deck, 2):
        assert (await colleague.get(f"{API}{path}")).status_code == 404, path
    assert [i["id"] for i in (await colleague.get(f"{API}/me/artifacts/shared")).json()["items"]] == []
    for head in own:
        assert (await client.get(f"{API}/artifacts/{head}")).status_code == 404
    assert [i["id"] for i in (await client.get(f"{API}/me/artifacts")).json()["items"]] == [notes]

    # The colleague's artifacts are intact; the one nobody else reads is published to nobody any more.
    assert (await colleague.get(f"{API}/artifacts/{report}/versions/1/content")).content == b"%PDF-report"
    assert (await colleague.get(f"{API}/artifacts/{memo}/versions/1/content")).text == MEMO
    alone = (await colleague.get(f"{API}/artifacts/{report}")).json()
    still = (await colleague.get(f"{API}/artifacts/{memo}")).json()
    assert (alone["shared"], alone["published_version"], alone["kept"]) == (False, None, True)
    assert (still["shared"], still["published_version"]) == (True, 1)
    assert (await client.get(f"{API}/artifacts/{report}")).status_code == 404, "named in person no more"
    assert (await client.get(f"{API}/artifacts/{memo}")).status_code == 200, "a member of the organisation"

    # Audited in numbers, never a content.
    (journaled,) = await _audited("assistant.erasure.by_user")
    assert journaled.payload["others"]["artifacts"] == 4
    erased = await _audited("artifact.erase")
    assert sorted(row.target_id for row in erased) == own
    assert {row.payload["why"] for row in erased} == {"erasure by user"}
    unshared = [row for row in await _audited("artifact.unshare") if row.payload.get("reason")]
    assert sorted(row.target_id for row in unshared) == sorted([report, memo])
    assert {(row.payload["reason"], row.payload["subject"]) for row in unshared} == {("reader_erased", me)}
    said = json.dumps([row.payload for row in [journaled, *erased, *unshared]])
    assert not any(secret in said for secret in SECRETS)

    again = await client.delete(ME)
    assert again.status_code == 200, again.text
    left = {name: n for name, n in again.json()["others"].items() if name.startswith("artifact") and n}
    assert left == {"artifact_reads": 1}, "the memo they read since, as a member of the organisation"
    assert await _heads() == sorted([notes, report, memo])


async def test_the_erasure_by_user_erases_their_artifacts_bytes_first_and_what_names_them(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _erased_with_their_owner(client, enter, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_erasure_by_user_erases_their_artifacts_under_row_level_security(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _erased_with_their_owner(client, enter, store)


def _board_page() -> bytes:
    """A page that declares a shared collection `steps` and a private one `notes` (ADR 0314 §1)."""
    text = {"type": "string", "maxLength": 200}
    manifest = {
        "collections": [
            {"name": "steps", "scope": "shared", "schema": {"type": "object", "properties": {"label": text}}},
            {"name": "notes", "scope": "private", "schema": {"type": "object", "properties": {"text": text}}},
        ]
    }
    return (
        '<!doctype html><script type="application/tranibor-records+json">'
        f"{json.dumps(manifest)}</script><main>"
    ).encode()


async def _records_rows(head: str) -> list[tuple[str, str, str | None, str]]:
    """The head's records as (collection, id, whose private record, who wrote it last), as the platform sees
    them."""
    from tranibor_api.db.models import ArtifactDataRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(ArtifactDataRecord)
            .where(ArtifactDataRecord.head_id == head)
            .order_by(ArtifactDataRecord.id)
        )
        rows = found.scalars()
        return sorted((r.collection, r.record_id, r.owner_user_id, r.updated_by) for r in rows)


async def _records_erased_with_their_reader(client: AsyncClient, enter: Enter, store: Refusing) -> None:
    """S97-09g (ADR 0314 §9): the administrator wrote records on the colleague's `board`, which a discussion
    of the installation wrote, and on `other`, which a discussion of no installation wrote; both are shared
    with them as an editor. Their erasure by user takes their private record on `board` and leaves their
    name on none of its shared ones, as the end of their membership does; `other` is not the installation's,
    and stays as it is. The colleague's own records are whole."""
    from tranibor_api.services import artifact_records

    artifact_records.WRITES._windows.clear()
    await records_turned()
    installation = await _assistant(client)
    colleague = await enter(COLLEAGUE, org_role="contributor")
    me, them = await _user_id(ADMIN), await _user_id(COLLEAGUE)
    theirs = await _open(installation, COLLEAGUE)
    elsewhere = await conversations._open("northwind", COLLEAGUE)
    board = await _discussion_artifact(
        store, theirs, _board_page(), name="board", type_="html", layout="page"
    )
    other = await _discussion_artifact(
        store, elsewhere, _board_page(), name="other", type_="html", layout="page"
    )
    for head in (board, other):
        await _shared(colleague, head, "user", subject=me, role="editor")
        for person, collection, record, data in (
            (client, "steps", "mine", {"label": "Book the room"}),
            (client, "notes", "mine", {"text": "Ask about the budget"}),
            (colleague, "steps", "theirs", {"label": "Send the agenda"}),
            (colleague, "notes", "theirs", {"text": "Bring the badge"}),
        ):
            put = await person.put(
                f"{API}/artifacts/{head}/records/{collection}/{record}", json={"data": data}
            )
            assert put.status_code == 201, put.text

    gone = await client.delete(ME)
    assert gone.status_code == 200, gone.text
    others = gone.json()["others"]
    assert (others["artifact_records"], others["artifact_records_pseudonymised"]) == (1, 1)

    (notes_theirs, steps_mine, steps_theirs) = await _records_rows(board)
    assert steps_mine[:3] == ("steps", "mine", None) and steps_mine[3].startswith("former-reader:")
    assert steps_theirs == ("steps", "theirs", None, them)
    assert notes_theirs == ("notes", "theirs", them, them), "the colleague's private record is theirs"
    assert await _records_rows(other) == [
        ("notes", "mine", me, me),
        ("notes", "theirs", them, them),
        ("steps", "mine", None, me),
        ("steps", "theirs", None, them),
    ], "a head no discussion of the installation wrote is another erasure's"
    listed = await colleague.get(f"{API}/artifacts/{board}/records/steps")
    assert sorted(item["id"] for item in listed.json()["items"]) == ["mine", "theirs"], "shared records stay"


async def test_the_erasure_by_user_takes_their_private_records_on_others_artifacts_and_their_name(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _records_erased_with_their_reader(client, enter, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_erasure_by_user_takes_their_records_on_others_artifacts_under_row_level_security(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _records_erased_with_their_reader(client, enter, store)


async def _erased_after_they_left(client: AsyncClient, enter: Enter, store: Refusing) -> None:
    """The colleague is removed from the organisation first, and erased later. They left: `report` (a file,
    kept, shared with nobody: what was shared would have changed hands), `memo` (inline, nobody kept, in a
    discussion that still exists) and a first-read mark on the administrator's `deck`, shared with them in
    person. Someone who never was a member asks too."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead, ArtifactRead

    installation = await _assistant(client)
    colleague = await enter(COLLEAGUE, org_role="contributor")
    stranger = await enter("stranger@elsewhere.dev")
    them = await _user_id(COLLEAGUE)
    mine, theirs = await _open(installation), await _open(installation, COLLEAGUE)
    deck = await _discussion_artifact(store, mine, b"%PDF-deck", name="deck")
    report = await _discussion_artifact(store, theirs, b"%PDF-report", name="report")
    memo = await _discussion_artifact(store, theirs, None, name="memo", type_="markdown", content=MEMO)
    await _shared(client, deck, "user", subject=them)
    assert (await colleague.put(f"{API}/artifacts/{report}/keep")).status_code == 200
    assert (await colleague.get(f"{API}/artifacts/{deck}")).status_code == 200

    removed = await client.delete(f"{ORG}/members/{them}")
    assert removed.status_code == 204, removed.text
    assert (await colleague.get(f"{ORG}/assistants")).status_code in {403, 404}, "a member no more"
    assert await _heads() == sorted([deck, report, memo]), "what they left stays until they erase it"

    # Someone the organisation holds nothing of is refused, in the same words whatever exists.
    refusals = {
        ME: "northwind",
        f"{API}/me/assistants/northwind/no-such-assistant": "northwind",
        f"{API}/me/assistants/no-such-organisation/investment-assistant": "no-such-organisation",
    }
    for path, org in refusals.items():
        refused = await stranger.delete(path)
        assert refused.status_code == 403, (path, refused.text)
        assert refused.json()["detail"] == f"the data of an assistant of {org} is its members'", path
    assert (await colleague.delete(f"{API}/me/assistants/northwind/no-such-assistant")).status_code == 403
    assert await _heads() == sorted([deck, report, memo]) and await _conversation(theirs) is not None
    assert await _audited("assistant.erasure.by_user") == []

    # The bytes first, for them as for a member.
    store.refused = report
    assert (await colleague.delete(ME)).status_code == 502
    assert await _heads() == sorted([deck, report, memo]) and await _conversation(theirs) is not None

    store.refused = None
    gone = await colleague.delete(ME)
    assert gone.status_code == 200, gone.text
    receipt = gone.json()
    assert receipt["conversations"] == 1
    others = receipt["others"]
    assert (others["artifacts"], others["artifact_revisions"], others["artifact_files"]) == (2, 2, 1)
    assert await _heads() == [deck] and _files(store) == [deck]
    assert await _conversation(theirs) is None
    # Nothing names them any more: no grant on what was theirs, no grant to them, no mark of theirs.
    # (Their removal may already have taken the grants: only what is left is asserted.)
    assert await _rows(ArtifactGrant) == [] and await _rows(ArtifactRead) == []
    assert (await _rows(ArtifactHead, id=deck))[0].published_version is None, "published to nobody"
    for head in (report, memo):
        assert (await client.get(f"{API}/artifacts/{head}")).status_code == 404
    (journaled,) = await _audited("assistant.erasure.by_user")
    assert (journaled.actor_id, journaled.payload["others"]["artifacts"]) == (them, 2)

    # Everything went: there is nothing left to say yes to, and they are answered like the stranger.
    again = await colleague.delete(ME)
    assert again.status_code == 403 and again.json()["detail"].endswith("is its members'"), again.text
    assert len(await _audited("assistant.erasure.by_user")) == 1


async def _erased_after_a_hand_over(client: AsyncClient, enter: Enter, store: Refusing) -> None:
    """The colleague shared `report` with the administrator, left, and erases their data within the week:
    it changes hands first, then what is theirs alone goes, their own copy and its bytes, and the
    administrator's artifact stays whole."""
    from tranibor_api.db.models import ArtifactHead

    installation = await _assistant(client)
    colleague = await enter(COLLEAGUE, org_role="contributor")
    me, them = await _user_id(ADMIN), await _user_id(COLLEAGUE)
    theirs = await _open(installation, COLLEAGUE)
    report = await _discussion_artifact(store, theirs, b"%PDF-report", name="report")
    await _shared(colleague, report, "user", subject=me)
    removed = await client.delete(f"{ORG}/members/{them}")
    assert removed.status_code == 204, removed.text
    assert await _rows(ArtifactHead, owner_user_id=them), "nothing has changed hands yet"

    gone = await colleague.delete(ME)
    assert gone.status_code == 200, gone.text
    others = gone.json()["others"]
    assert (others["artifacts"], others["artifact_files"]) == (1, 1)
    assert await _heads() == [report]
    (handed,) = await _audited("artifact.hand_over")
    assert handed.payload["left_with_before"] != report
    assert [key.split("/")[3] for key in store.objects] == [me]
    content = await client.get(f"{API}/artifacts/{report}/versions/1/content")
    assert content.status_code == 200 and content.content == b"%PDF-report"


async def test_what_was_handed_over_outlives_the_erasure_of_whoever_left(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _erased_after_a_hand_over(client, enter, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_what_was_handed_over_outlives_the_erasure_under_row_level_security(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _erased_after_a_hand_over(client, enter, store)


async def test_someone_removed_from_the_organisation_still_erases_what_they_left_there(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _erased_after_they_left(client, enter, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_someone_removed_from_the_organisation_erases_what_they_left_under_row_level_security(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _erased_after_they_left(client, enter, store)


async def test_the_grants_that_named_an_erased_person_free_their_places_under_the_cap(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,
    offline: Path,
    enter: Enter,
    store: Refusing,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A head is shared with a bounded number of subjects (`MAX_GRANTS`), and a grant that names someone
    who was erased would hold one of those places for nobody."""
    from tranibor_api.services import artifact_grants

    monkeypatch.setattr(artifact_grants, "MAX_GRANTS", 2)
    installation = await _assistant(client)
    colleague = await enter(COLLEAGUE, org_role="contributor")
    await enter("third@northwind.dev", org_role="viewer")
    them, third = await _user_id(COLLEAGUE), await _user_id("third@northwind.dev")
    deck = await _discussion_artifact(store, await _open(installation), b"%PDF-deck", name="deck")
    await _shared(client, deck, "user", subject=them)
    await _shared(client, deck)

    async def held() -> list[str]:
        return [
            g["subject_type"] for g in (await client.get(f"{API}/artifacts/{deck}/grants")).json()["grants"]
        ]

    full = await client.post(
        f"{API}/artifacts/{deck}/grants", json={"subject_type": "user", "subject": third}
    )
    assert full.status_code == 409, full.text
    assert sorted(await held()) == ["org", "user"]

    gone = await colleague.delete(ME)
    assert gone.status_code == 200 and gone.json()["others"]["artifact_grants_received"] == 1, gone.text
    assert await held() == ["org"], "the count went down"
    await _shared(client, deck, "user", subject=third)
    assert sorted(await held()) == ["org", "user"]


async def test_a_head_remembers_the_installation_of_the_discussion_that_wrote_it(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    """What the erasures find a head by once its discussion is gone: read from the discussion when the head
    is created, never from what a caller says, and only from a discussion of the head's owner."""
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    installation = await _assistant(client)
    await enter(COLLEAGUE, org_role="contributor")
    mine, theirs = await _open(installation), await _open(installation, COLLEAGUE)
    plain = await conversations._open("northwind", ADMIN)

    written = await _discussion_artifact(store, mine, b"%PDF-1")
    await _discussion_artifact(store, mine, b"%PDF-2")  # a second version changes nothing
    outside = await _discussion_artifact(store, plain, b"%PDF-plain")
    org_id, me = await _ids(ADMIN)
    claimed: dict[str, str] = {}
    async with session_scope(orgs="*") as session:
        # A colleague's discussion, and no discussion at all, named as the origin of the administrator's.
        for origin in (theirs, "no-such-discussion"):
            head, _ = await person_artifacts.write_revision(
                session,
                store,
                org_id=org_id,
                owner_user_id=me,
                origin=origin,
                name="x",
                type_="markdown",
                content="x",
            )
            claimed[origin] = head.id
    remembered = {head.id: head.installation_id for head in await _rows(ArtifactHead)}
    assert remembered == {
        written: installation,
        outside: None,
        claimed[theirs]: None,
        claimed["no-such-discussion"]: None,
    }

    # It outlives the discussion, which is the point.
    await _kept(client, written)
    assert (await client.delete(f"{conversations.ME}/{mine}")).status_code == 204
    (kept,) = await _rows(ArtifactHead, id=written)
    assert kept.installation_id == installation


# ───────────────────────── by subject ─────────────────────────


async def _subject_keys() -> list[str]:
    from tranibor_api.db.models import AssistantRead

    return sorted(row.subject_key for row in await _rows(AssistantRead))


async def _erased_with_a_subject(client: AsyncClient, enter: Enter, store: Refusing) -> None:
    """The auditor erases one subject. The colleague's discussion `about` read about it an hour ago: its
    `report` has a version from before (v1) and two from after (v2, published; v3, the content of v1 again),
    its `summary` was written after, its `early` before. The administrator's discussion `resolved` resolved
    the subject and the journal holds no line of it. The colleague's discussion `gone` read about it, then
    was deleted: its kept `relic` outlived it. The discussion `other` read about ANOTHER subject."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactRead

    installation = await _assistant(client)
    colleague = await enter(COLLEAGUE, org_role="contributor")
    me = await _user_id(ADMIN)
    about, gone = await _open(installation, COLLEAGUE), await _open(installation, COLLEAGUE)
    resolved, other = await _open(installation), await _open(installation)
    await _resolved(resolved)
    before, read = utcnow() - timedelta(hours=2), utcnow() - timedelta(hours=1)

    report = await _discussion_artifact(store, about, b"%PDF-before")
    early = await _discussion_artifact(store, about, b"%PDF-early", name="early")
    for head in (report, early):
        await _written_at(head, before)
    await _discussion_artifact(store, about, b"%PDF-after")
    await _shared(colleague, report, "user", subject=me)  # publishes version 2
    await _discussion_artifact(store, about, b"%PDF-before")  # version 3: the bytes of version 1 again
    summary = await _discussion_artifact(store, about, None, name="summary", type_="markdown", content=MEMO)
    await _shared(colleague, summary)
    view = await _discussion_artifact(store, resolved, None, name="view", type_="markdown", content=PLAN)
    relic = await _discussion_artifact(store, gone, b"%PDF-relic", name="relic")
    unrelated = await _discussion_artifact(store, other, b"%PDF-unrelated", name="unrelated")
    await _kept(client, view)
    await _kept(colleague, relic)
    assert (await colleague.delete(f"{conversations.ME}/{gone}")).status_code == 204
    for conversation, key in ((about, ISIN), (gone, ISIN), (other, "ISIN-OTHER")):
        email = ADMIN if conversation == other else COLLEAGUE
        await _journaled(installation, email, conversation, key, read)
    everything = sorted([report, early, summary, view, relic, unrelated])
    for person, head in ((colleague, report), (colleague, summary), (client, view), (colleague, relic)):
        assert (await person.get(f"{API}/artifacts/{head}")).json()["kept"] is True, "kept, or shared: kept"
    assert [r.version for r in await _revisions(report)] == [1, 2, 3]
    assert (await client.get(f"{API}/artifacts/{report}/versions/2/content")).content == b"%PDF-after"
    assert len(_files(store)) == 5, "versions 1 and 3 of the report are one object"

    # An export says how many revisions an erasure would delete, and deletes none.
    exported = await client.post(ERASURE, json={"subject": SUBJECT, "mode": "export"})
    assert exported.status_code == 200, exported.text
    assert exported.json()["person_artifact_revisions"] == 5
    assert not any(secret in exported.text for secret in SECRETS), "a number: never what an artifact says"
    assert await _heads() == everything and len(_files(store)) == 5

    # The store refuses the relic's bytes: no revision goes, and the subject is still to erase.
    store.refused = relic
    refused = await client.post(ERASURE, json={"subject": SUBJECT, "mode": "erase"})
    assert refused.status_code == 502, refused.text
    assert await _heads() == everything
    assert [r.version for r in await _revisions(report)] == [1, 2, 3]
    assert await _subject_keys() == sorted([ISIN, ISIN, "ISIN-OTHER"]), "the journal still names it"
    assert (await _conversation(resolved)).resolved_subjects != []
    assert await _audited("artifact.erase") == []

    store.refused = None
    erased = await client.post(ERASURE, json={"subject": SUBJECT, "mode": "erase"})
    assert erased.status_code == 200, erased.text
    assert erased.json()["person_artifact_revisions_erased"] == 5
    assert erased.json()["person_artifacts_erased"] == 3
    assert erased.json()["conversations_redacted"] == 1

    # What was written before the read, or in a discussion that never read about it, stays.
    assert await _heads() == sorted([report, early, unrelated])
    assert [r.version for r in await _revisions(report)] == [1]
    assert _files(store) == sorted([report, early, unrelated]), "the object version 1 still names is kept"
    owner = await colleague.get(f"{API}/artifacts/{report}/versions/1/content")
    assert owner.status_code == 200 and owner.content == b"%PDF-before"
    for head in (summary, relic):
        assert (await colleague.get(f"{API}/artifacts/{head}")).status_code == 404
    assert (await client.get(f"{API}/artifacts/{view}")).status_code == 404

    # The published version went: nothing is published, the reader gets 404, and the grant stays.
    head = (await colleague.get(f"{API}/artifacts/{report}")).json()
    assert (head["version"], head["published_version"], head["shared"]) == (1, None, True)
    assert head["kept"] is True, "what is left of it is still kept"
    for path in (*_reads(report, 2), *_reads(report, 1)):
        assert (await client.get(f"{API}{path}")).status_code == 404, path
    assert [(g.head_id, g.subject) for g in await _rows(ArtifactGrant)] == [(report, me)]
    assert await _rows(ArtifactRead) == [], "the mark of a version that no longer exists"
    # No other version was published in its place: the owner publishes one that stays.
    published = await colleague.post(f"{API}/artifacts/{report}/publish", json={"version": 1})
    assert published.status_code == 200, published.text
    assert (await client.get(f"{API}/artifacts/{report}/versions/1/content")).content == b"%PDF-before"

    rows = {row.target_id: row.payload for row in await _audited("artifact.erase")}
    assert sorted(rows) == sorted([report, summary, view, relic])
    assert {payload["why"] for payload in rows.values()} == {"erasure by subject"}
    assert not any("name" in payload for payload in rows.values()), "a name may be what names the subject"
    assert (rows[report]["versions"], rows[report]["remaining"], rows[report]["unpublished"]) == (2, 1, True)
    said = json.dumps(list(rows.values()))
    assert ISIN not in said and not any(secret in said for secret in SECRETS)

    again = await client.post(ERASURE, json={"subject": SUBJECT, "mode": "erase"})
    assert again.status_code == 200 and again.json()["person_artifact_revisions_erased"] == 0, again.text
    assert await _heads() == sorted([report, early, unrelated])


async def test_the_erasure_by_subject_erases_the_revisions_written_once_the_discussion_read_about_it(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _erased_with_a_subject(client, enter, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_erasure_by_subject_erases_the_revisions_under_row_level_security(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _erased_with_a_subject(client, enter, store)


async def test_a_discussion_deleted_with_a_subject_takes_what_nobody_kept_and_names_none_of_it(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Refusing
) -> None:
    """`conversations: delete`: what is left of the discussion's artifacts goes with it unless its owner
    keeps it, and its audit row says who erased it and why, as the erasure's others do, without its name."""
    installation = await _assistant(client)
    discussion = await _open(installation)
    await _resolved(discussion)
    draft = await _discussion_artifact(store, discussion, b"%PDF-draft", name="zorblatt-draft")
    kept = await _discussion_artifact(store, discussion, b"%PDF-kept", name="kept")
    for head in (draft, kept):
        await _written_at(head, utcnow() - timedelta(hours=2))
    await _kept(client, kept)
    await _journaled(installation, ADMIN, discussion, ISIN, utcnow() - timedelta(hours=1))

    body = {"subject": SUBJECT, "mode": "erase", "conversations": "delete"}
    erased = await client.post(ERASURE, json=body)
    assert erased.status_code == 200, erased.text
    assert erased.json()["person_artifact_revisions_erased"] == 0, "both were written before the read"
    assert await _conversation(discussion) is None
    assert await _heads() == [kept] and _files(store) == [kept]
    (row,) = await _audited("artifact.erase")
    assert (row.target_id, row.actor_id) == (draft, await _user_id(ADMIN))
    assert row.payload == {"origin": discussion, "versions": 1, "why": "erasure by subject"}


async def test_a_subject_a_resolver_answered_among_others_is_erased_from_that_read_on(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Refusing
) -> None:
    """A line of the journal names one subject, the first its result carried; a resolver may answer several.
    The discussion resolved two subjects in one read an hour ago, journaled under the OTHER one, and the
    journal names this one half an hour later: what was written in between goes too."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    installation = await _assistant(client)
    discussion = await _open(installation)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, discussion)
        assert record is not None
        record.resolved_subjects = [
            {"type": SUBJECT["type"], "key": key, "need": "market_data"} for key in ("ISIN-OTHER", ISIN)
        ]
    now = utcnow()
    await _journaled(installation, ADMIN, discussion, "ISIN-OTHER", now - timedelta(minutes=60))
    await _journaled(installation, ADMIN, discussion, ISIN, now - timedelta(minutes=30))
    before = await _discussion_artifact(store, discussion, b"%PDF-before", name="before")
    between = await _discussion_artifact(store, discussion, b"%PDF-between", name="between")
    after = await _discussion_artifact(store, discussion, b"%PDF-after", name="after")
    await _written_at(before, now - timedelta(minutes=90))
    await _written_at(between, now - timedelta(minutes=45))
    await _kept(client, before, between, after)

    erased = await client.post(ERASURE, json={"subject": SUBJECT, "mode": "erase"})
    assert erased.status_code == 200, erased.text
    assert erased.json()["person_artifact_revisions_erased"] == 2
    assert await _heads() == [before] and _files(store) == [before]


async def _called_nothing_by_an_erased_revision(client: AsyncClient, enter: Enter, store: Refusing) -> None:
    """The colleague's discussion read about the subject an hour ago. Version 1 of each of its three artifacts
    is from before, under a neutral title. Since then: `late` got a version 2 titled with the subject, which
    was published, then version 1 again, under that same title; `unread` got the same version 2, and its
    readers were left with the title version 1 was published under; `again` got no version, only its first
    content under a title that names the subject, and was shared then. `named` was written after, under
    the subject's name. Nobody reads a word of those titles again, and what is left of the artifacts is
    still there."""
    from tranibor_api.db.models import ArtifactHead

    installation = await _assistant(client)
    colleague = await enter(COLLEAGUE, org_role="contributor")
    about = await _open(installation, COLLEAGUE)
    told = "Dismissal of ZORBLATT"

    async def written(name: str, content: str, title: str, layout: str) -> str:
        return await _discussion_artifact(
            store, about, None, name=name, type_="markdown", content=content, title=title, layout=layout
        )

    heads = [await written(name, PLAN, "Neutral", "document") for name in ("late", "unread", "again")]
    late, unread, again = heads
    for head in heads:
        await _written_at(head, utcnow() - timedelta(hours=2))
    for head in (late, unread):
        await _shared(colleague, head)
    await _journaled(installation, COLLEAGUE, about, ISIN, utcnow() - timedelta(hours=1))
    for name in ("late", "unread"):
        await written(name, MEMO, told, "slides")
    await written("again", PLAN, told, "slides")
    named = await written("dismissal-of-zorblatt", MEMO, told, "document")
    await _shared(colleague, again)
    for version in (2, 1):
        published = await colleague.post(f"{API}/artifacts/{late}/publish", json={"version": version})
        assert published.status_code == 200, published.text
    last_written = {head.id: head.updated_at for head in await _rows(ArtifactHead)}

    paths = [f"/artifacts/{head}" for head in heads]
    exports = [f"/artifacts/{head}/versions/1/export?format=md" for head in heads]

    async def what_they_are_told() -> str:
        said: list[str] = []
        for person, listing in ((colleague, "/me/artifacts"), (client, "/me/artifacts/shared")):
            for path in (listing, *paths, *exports):
                answer = await person.get(f"{API}{path}")
                assert answer.status_code == 200, answer.text
                said += [answer.text, answer.headers.get("content-disposition", "")]
        return "\n".join(said)

    for head, title in ((late, told), (unread, "Neutral"), (again, told)):
        shown = (await client.get(f"{API}/artifacts/{head}")).json()
        assert (shown["title"], shown["published_version"]) == (title, 1)
    before = await what_they_are_told()
    assert before.count(told) > 6 and "Dismissal%20of%20ZORBLATT.md" in before, "what is to go was there"

    erased = await client.post(ERASURE, json={"subject": SUBJECT, "mode": "erase"})
    assert erased.status_code == 200, erased.text
    report = erased.json()
    assert (report["person_artifact_revisions_erased"], report["person_artifacts_erased"]) == (3, 1)

    assert await _heads() == sorted(heads), "a head named after the read went whole"
    assert "zorblatt" not in (await what_they_are_told()).lower()
    for head, name in zip(heads, ("late", "unread", "again"), strict=True):
        assert [r.version for r in await _revisions(head)] == [1]
        owners = (await colleague.get(f"{API}/artifacts/{head}")).json()
        assert (owners["name"], owners["title"], owners["layout"]) == (name, None, None)
        assert (owners["version"], owners["published_version"]) == (1, 1), "still published"
        readers = (await client.get(f"{API}/artifacts/{head}")).json()
        assert (readers["title"], readers["layout"]) == (name, None), "called by its name"
        assert (await client.get(f"{API}/artifacts/{head}/versions/1/content")).text == PLAN
    for row in await _rows(ArtifactHead):
        kept = (row.title, row.layout, row.published_title, row.published_layout)
        assert kept == (None, None, None, None), "in the rows too, whoever is shown them"
        assert row.updated_at == last_written[row.id], "an erasure is no write"

    # The erasure's own audit rows name no artifact. (The rows written before it are never rewritten.)
    rows = {row.target_id: row.payload for row in await _audited("artifact.erase")}
    assert {head: payload["versions"] for head, payload in rows.items()} == {
        late: 1, unread: 1, again: 0, named: 1
    }  # fmt: skip
    assert "zorblatt" not in json.dumps(list(rows.values())).lower()
    assert not any("name" in payload for payload in rows.values())

    # Read about again and erased again: nothing is left to take, and no audit row says otherwise.
    await _journaled(installation, COLLEAGUE, about, ISIN, utcnow() - timedelta(hours=1))
    twice = await client.post(ERASURE, json={"subject": SUBJECT, "mode": "erase"})
    assert twice.json()["person_artifact_revisions_erased"] == 0, twice.text
    assert len(await _audited("artifact.erase")) == 4

    # Written again, it has a title again, which its readers are told once that version is published.
    await written("late", MEMO, "Neutral again", "sheet")
    assert (await client.get(f"{API}/artifacts/{late}")).json()["title"] == "late"
    await colleague.post(f"{API}/artifacts/{late}/publish", json={"version": 2})
    shown = (await client.get(f"{API}/artifacts/{late}")).json()
    assert (shown["title"], shown["layout"]) == ("Neutral again", "sheet")


async def test_the_erasure_by_subject_leaves_no_title_an_erased_revision_gave(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _called_nothing_by_an_erased_revision(client, enter, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_erasure_by_subject_leaves_no_title_under_row_level_security(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    await _called_nothing_by_an_erased_revision(client, enter, store)


# ───────────────────────── an erasure while somebody writes ─────────────────────────


async def _soon(task: asyncio.Task[Any]) -> bool:
    """Whether the task ends within a moment; it goes on either way."""
    done, _ = await asyncio.wait({task}, timeout=1.0)
    return bool(done)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
@pytest.mark.parametrize("by", ["user", "subject"])
async def test_an_erasure_waits_for_a_revision_being_written_and_takes_its_bytes(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Refusing, by: str
) -> None:
    """Otherwise the revision's row would go with its head and its bytes would stay, under a key nothing
    lists any more; or, by subject, the revision would stay with what it says of the subject. The version
    written before the discussion's first read about the subject goes by user, and stays by subject."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    installation = await _assistant(client)
    discussion = await _open(installation)
    deck = await _discussion_artifact(store, discussion, b"%PDF-1", name="deck")
    await _written_at(deck, utcnow() - timedelta(hours=2))
    await _journaled(installation, ADMIN, discussion, ISIN, utcnow() - timedelta(hours=1))
    await _kept(client, deck)
    org_id, me = await _ids(ADMIN)
    async with session_scope(orgs="*") as session:
        await person_artifacts.write_revision(
            session, store, org_id=org_id, owner_user_id=me, origin=discussion, name="deck", type_="pdf",
            data=b"%PDF-2",
        )  # fmt: skip
        erasure = asyncio.create_task(
            client.delete(ME)
            if by == "user"
            else client.post(ERASURE, json={"subject": SUBJECT, "mode": "erase"})
        )
        assert not await _soon(erasure), "the erasure waits for the write"
    gone = await asyncio.wait_for(erasure, 30)
    assert gone.status_code == 200, gone.text
    stays = {} if by == "user" else {deck: [1]}
    assert {head: [r.version for r in await _revisions(head)] for head in await _heads()} == stays
    assert _files(store) == list(stays)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_a_write_waits_for_an_erasure_under_way_and_leaves_no_bytes_without_a_row(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Refusing
) -> None:
    """The bytes of a revision are put before its row: put under a head that is going, they would stay
    behind it. The write waits, finds no head, and makes one of its own."""
    installation = await _assistant(client)
    discussion = await _open(installation)
    deck = await _discussion_artifact(store, discussion, b"%PDF-1", name="deck")
    store.hold, store.deleting = asyncio.Event(), asyncio.Event()
    erasure = asyncio.create_task(client.delete(f"{API}/artifacts/{deck}"))
    await asyncio.wait_for(store.deleting.wait(), 30)
    write = asyncio.create_task(_discussion_artifact(store, discussion, b"%PDF-2", name="deck"))
    waited = not await _soon(write)
    store.hold.set()
    assert (await asyncio.wait_for(erasure, 30)).status_code == 204
    fresh = await asyncio.wait_for(write, 30)
    assert waited and fresh != deck
    assert await _heads() == [fresh] and _files(store) == [fresh]


@without_postgres
@pytest.mark.usefixtures("on_postgres")
@pytest.mark.parametrize("gesture", ["keep", "share"])
async def test_an_artifact_kept_while_its_discussion_is_being_deleted_stays(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Refusing, gesture: str
) -> None:
    """The deletion looks for what nobody kept while the owner's gesture is not committed yet: it waits for
    it, and what it then finds kept stays, its row and its bytes. What nobody kept goes all the same."""
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    installation = await _assistant(client)
    discussion = await _open(installation)
    deck = await _discussion_artifact(store, discussion, b"%PDF-deck", name="deck")
    await _discussion_artifact(store, discussion, b"%PDF-draft", name="draft")
    async with session_scope(orgs="*") as session:
        if gesture == "share":  # which holds the head first, and keeps
            await person_artifacts.lock_heads(session, [deck])
        await session.execute(
            update(ArtifactHead)
            .where(ArtifactHead.id == deck)
            .values(kept_at=utcnow(), updated_at=ArtifactHead.updated_at)
        )
        deletion = asyncio.create_task(client.delete(f"{conversations.ME}/{discussion}"))
        assert not await _soon(deletion), "the deletion waits for the owner's gesture"
    assert (await asyncio.wait_for(deletion, 30)).status_code == 204
    assert await _conversation(discussion) is None
    assert await _heads() == [deck] and _files(store) == [deck]
    assert (await client.get(f"{API}/artifacts/{deck}/versions/1/content")).content == b"%PDF-deck"
    assert (await client.get(f"{API}/artifacts/{deck}")).json()["kept"] is True


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_two_people_who_share_with_each_other_are_erased_at_the_same_moment(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    """Each erasure changes the other's artifact (the grant that names them goes). It holds every head it
    changes at once, its own and the other's: the second waits for the first, and neither waits for what
    the other holds."""
    from tranibor_api.db.models import ArtifactGrant

    installation = await _assistant(client)
    colleague = await enter(COLLEAGUE, org_role="contributor")
    me, them = await _user_id(ADMIN), await _user_id(COLLEAGUE)
    mine = await _discussion_artifact(store, await _open(installation), b"%PDF-mine", name="mine")
    theirs = await _discussion_artifact(store, await _open(installation, COLLEAGUE), b"%PDF-t", name="t")
    await _shared(client, mine, "user", subject=them)
    await _shared(colleague, theirs, "user", subject=me)

    store.hold, store.deleting = asyncio.Event(), asyncio.Event()
    first = asyncio.create_task(client.delete(ME))
    await asyncio.wait_for(store.deleting.wait(), 30)
    second = asyncio.create_task(colleague.delete(ME))
    assert not await _soon(second)
    store.hold.set()
    answers = await asyncio.wait_for(asyncio.gather(first, second), 60)
    assert [answer.status_code for answer in answers] == [200, 200]
    assert await _heads() == [] and store.objects == {} and await _rows(ArtifactGrant) == []


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_a_membership_that_ends_waits_for_the_owner_who_is_removing_the_same_grant(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, enter: Enter, store: Refusing
) -> None:
    """The owner's gesture holds the head, then removes the grant. What ends a membership takes the same two
    in the same order, so it waits; the other way round, each would hold what the other wants."""
    from sqlalchemy import delete
    from tranibor_api.db.models import ArtifactGrant
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    installation = await _assistant(client)
    await enter(COLLEAGUE, org_role="contributor")
    them = await _user_id(COLLEAGUE)
    deck = await _discussion_artifact(store, await _open(installation), b"%PDF-deck", name="deck")
    await _shared(client, deck, "user", subject=them)
    async with session_scope(orgs="*") as session:
        await person_artifacts.lock_heads(session, [deck])
        removal = asyncio.create_task(client.delete(f"{ORG}/members/{them}"))
        assert not await _soon(removal), "the removal waits for the head"
        await asyncio.wait_for(
            session.execute(delete(ArtifactGrant).where(ArtifactGrant.head_id == deck)), 30
        )
    assert (await asyncio.wait_for(removal, 30)).status_code == 204
    assert await _rows(ArtifactGrant) == []
    reasons = [row.payload.get("reason") for row in await _audited("artifact.unshare")]
    assert "member_removed" not in reasons, "already gone: nothing to remove, nothing to say"


# ───────────────────────── the retention: what belongs to nothing ─────────────────────────


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_retention_leaves_an_artifact_its_owner_is_keeping(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Refusing
) -> None:
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.assistant_retention import purge_once
    from tranibor_api.services.person_artifacts import ORPHAN_AFTER_DAYS

    installation = await _assistant(client)
    deleted = await _open(installation)
    head = await _discussion_artifact(store, deleted, b"%PDF-orphan", name="orphan")
    await _kept(client, head)
    assert (await client.delete(f"{conversations.ME}/{deleted}")).status_code == 204
    long_ago = utcnow() - timedelta(days=ORPHAN_AFTER_DAYS + 1)

    def kept_at(moment: datetime | None) -> Any:
        return update(ArtifactHead).where(ArtifactHead.id == head).values(kept_at=moment, updated_at=long_ago)

    async def one_pass() -> int:
        async with session_scope(orgs=ALL_ORGS) as session:
            return (await purge_once(session))["orphan_artifacts"]

    async with session_scope(orgs="*") as session:
        await session.execute(kept_at(None))
    async with session_scope(orgs="*") as session:
        await session.execute(kept_at(utcnow()))  # not committed yet: the pass runs meanwhile
        assert await asyncio.wait_for(one_pass(), 10) == 0
    assert await one_pass() == 0
    assert await _heads() == [head] and _files(store) == [head]


async def test_the_retention_erases_an_artifact_nobody_kept_whose_discussion_is_gone(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Refusing
) -> None:
    """S95-04 left it: stopping to keep an artifact at the very moment its discussion is deleted leaves a
    head that is neither kept nor in a discussion. Nothing erased it; the retention's pass does, thirty days
    after its last write."""
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.assistant_retention import purge_once
    from tranibor_api.services.conversation_turns import DEFAULT_RETENTION_DAYS
    from tranibor_api.services.person_artifacts import ORPHAN_AFTER_DAYS

    assert ORPHAN_AFTER_DAYS == DEFAULT_RETENTION_DAYS, "the retention of a discussion that names none"
    installation = await _assistant(client)
    deleted, living = await _open(installation), await _open(installation)
    orphan = await _discussion_artifact(store, deleted, b"%PDF-orphan", name="orphan")
    held_back = await _discussion_artifact(store, deleted, b"%PDF-held", name="held")
    recent = await _discussion_artifact(store, deleted, b"%PDF-recent", name="recent")
    kept = await _discussion_artifact(store, deleted, b"%PDF-kept", name="kept")
    alive = await _discussion_artifact(store, living, b"%PDF-alive", name="alive")
    await _kept(client, orphan, held_back, recent, kept)
    assert (await client.delete(f"{conversations.ME}/{deleted}")).status_code == 204
    long_ago = utcnow() - timedelta(days=ORPHAN_AFTER_DAYS + 1)
    for head in (orphan, held_back, kept, alive):
        await _written_at(head, long_ago)
    # What the race leaves: the unkeep's statement lands after the deletion looked for unkept artifacts.
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(ArtifactHead)
            .where(ArtifactHead.id.in_([orphan, held_back, recent]))
            .values(kept_at=None, updated_at=ArtifactHead.updated_at)
        )
    listed = (await client.get(f"{API}/me/artifacts", params={"kept": "false"})).json()["items"]
    assert sorted(i["id"] for i in listed) == sorted([orphan, held_back, recent, alive])

    store.refused = held_back
    async with session_scope(orgs=ALL_ORGS) as session:
        assert (await purge_once(session))["orphan_artifacts"] == 1
    assert await _heads() == sorted([held_back, recent, kept, alive]), "the refused one is whole"
    assert _files(store) == sorted([held_back, recent, kept, alive])
    (erased,) = await _audited("artifact.erase")
    assert (erased.target_id, erased.actor_kind, erased.payload["why"]) == (orphan, "system", "retention")

    store.refused = None
    async with session_scope(orgs=ALL_ORGS) as session:
        assert (await purge_once(session))["orphan_artifacts"] == 1, "the next pass tries again"
    assert await _heads() == sorted([recent, kept, alive]), "a recent one, a kept one, a living discussion's"
    assert _files(store) == sorted([recent, kept, alive])
    async with session_scope(orgs=ALL_ORGS) as session:
        assert (await purge_once(session))["orphan_artifacts"] == 0


# ───────────────────────── the retention an extension says (S95-17, ADR 0295 §15) ─────────────────────────


async def _kept_for_so_long(client: AsyncClient, store: Refusing) -> None:
    from tranibor_api import extensions
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.assistant_retention import purge_once

    discussion = await _open(await _assistant(client))
    names = ("old", "written", "published", "kept-again", "held", "unkept")
    heads = {name: await _discussion_artifact(store, discussion, name.encode(), name=name) for name in names}
    long_ago, lately = utcnow() - timedelta(days=100), utcnow() - timedelta(days=80)
    aged = {"kept_at": long_ago, "updated_at": long_ago, "published_at": long_ago}
    moved = {
        "written": {"updated_at": lately},
        "published": {"published_at": lately},
        "kept-again": {"kept_at": lately},
        "unkept": {"kept_at": None},
    }
    async with session_scope(orgs="*") as session:
        for name, head in heads.items():
            values = {**aged, **moved.get(name, {})}
            await session.execute(update(ArtifactHead).where(ArtifactHead.id == head).values(**values))

    async def one_pass() -> int:
        async with session_scope(orgs=ALL_ORGS) as session:
            return (await purge_once(session))["kept_artifacts"]

    assert await one_pass() == 0, "without an extension, what is kept is kept"
    answer: dict[str, Any] = {}

    async def provider(session: Any, org: str) -> Any:
        assert org == "northwind"
        if isinstance(answer["days"], Exception):
            raise answer["days"]
        return answer["days"]

    extensions.declare_kept_artifact_retention(provider)
    try:
        for wrong in (None, 101, 29, 0, -5, True, "90", RuntimeError("down")):
            answer["days"] = wrong
            assert await one_pass() == 0, wrong
        answer["days"], store.refused = 90, heads["held"]
        assert await one_pass() == 1
        assert await _heads() == _files(store) == sorted(set(heads.values()) - {heads["old"]})
        (erased,) = await _audited("artifact.erase")
        assert (erased.target_id, erased.payload["why"]) == (heads["old"], "retention")
        store.refused = None
        assert await one_pass() == 1, "the next pass tries again"
        answer["days"] = 30
        assert await one_pass() == 3 and await _heads() == [heads["unkept"]], "its discussion's, not kept"
    finally:
        extensions.reset()


async def test_what_people_kept_goes_after_the_time_an_extension_says(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Refusing
) -> None:
    await _kept_for_so_long(client, store)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_what_people_kept_goes_after_the_time_an_extension_says_under_row_level_security(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Refusing
) -> None:
    await _kept_for_so_long(client, store)
