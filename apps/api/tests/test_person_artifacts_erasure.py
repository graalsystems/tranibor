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
from tranibor_adapters.storage import ObjectStoreError
from tranibor_core import utcnow

from .conftest import without_postgres
from .kits import conversations
from .kits.assistant_data import _conversation, _discussion_artifact, _heads, _resolved, plugin_copy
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


class Refusing(FakeObjectStore):
    """An object store that will not delete the objects whose key holds `refused`: the bytes of one head."""

    refused: str | None = None
    #: Set, a deletion says it started (`deleting`) and waits for this before it goes on.
    hold: asyncio.Event | None = None
    deleting: asyncio.Event

    async def delete(self, key: str) -> None:
        if self.refused and self.refused in key:
            raise ObjectStoreError("delete refused")
        if self.hold is not None:
            self.deleting.set()
            await self.hold.wait()
        await super().delete(key)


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
        "artifact_revisions": 5,
        "artifact_files": 4,
        "artifact_grants": 2,
        "artifact_grants_received": 2,
        "artifact_reads": 2,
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


async def _erased_after_they_left(client: AsyncClient, enter: Enter, store: Refusing) -> None:
    """The colleague is removed from the organisation first, and erased later. They left: `report` (a file,
    kept, shared with the administrator), `memo` (inline, nobody kept, in a discussion that still exists)
    and a first-read mark on the administrator's `deck`, shared with them in person. Someone who never was
    a member asks too."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead, ArtifactRead

    installation = await _assistant(client)
    colleague = await enter(COLLEAGUE, org_role="contributor")
    stranger = await enter("stranger@elsewhere.dev")
    me, them = await _user_id(ADMIN), await _user_id(COLLEAGUE)
    mine, theirs = await _open(installation), await _open(installation, COLLEAGUE)
    deck = await _discussion_artifact(store, mine, b"%PDF-deck", name="deck")
    report = await _discussion_artifact(store, theirs, b"%PDF-report", name="report")
    memo = await _discussion_artifact(store, theirs, None, name="memo", type_="markdown", content=MEMO)
    await _shared(client, deck, "user", subject=them)
    await _shared(colleague, report, "user", subject=me)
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


async def _journaled(installation: str, email: str, conversation: str, key: str, at: datetime) -> None:
    """A line of the reads journal: the discussion read about the subject `key` at `at`."""
    from tranibor_api.db.models import AssistantRead
    from tranibor_api.db.session import session_scope

    org_id, user_id = await _ids(email)
    async with session_scope(orgs="*") as session:
        session.add(
            AssistantRead(
                org_id=org_id, installation_id=installation, user_id=user_id, conversation_id=conversation,
                need="market_data", operation="market_data__get_quote", subject_type=SUBJECT["type"],
                subject_key=key, at=at,
            )
        )  # fmt: skip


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
