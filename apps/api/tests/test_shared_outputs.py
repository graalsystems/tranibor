# SPDX-License-Identifier: Apache-2.0
"""A work item's output is shared with people who do not read the work item (S95-11, ADR 0295 §14).

The person who shares holds a copy: an artifact of theirs, whose revision is the work item's at the version
they chose. Its reader reads that version through the same routes as any shared artifact, and is told
nothing of the work item: not its id, its key, its title, its project or its run. Only a person who reads the
work item NOW shares one of its outputs, or publishes a later version of one. A work item marked by a
restricted base (ADR 0114) makes the copy restricted, and when it is marked after the share its readers read
nothing until the owner confirms. What is erased from the work item is not left readable in a copy.

The whole module runs a second time on PostgreSQL under row-level security
(`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`).
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import AsyncIterator, Awaitable, Iterator
from contextlib import AsyncExitStack
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, select, update
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_adapters.storage import ObjectStoreError

from .kits.person_artifacts import DECK, _digest, _revisions, _rows, _write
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
    a_ticket,
    copies,
    file_output,
    grants_of_base,
    mark,
    output,
    person,
    reads_it,
    reads_nothing,
    restricted_base,
    setting,
    share,
    shared,
)
from .test_knowledge_rights import _checkout

READER_KEYS = {
    "id",
    "access",
    "title",
    "layout",
    "owner",
    "published_version",
    "published_at",
    "type",
    "media_type",
    "size",
    "restricted",
}


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services import artifact_exports

    fake = FakeObjectStore()
    use_object_store(fake)
    artifact_exports.CACHE.clear()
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
    """A work item of `billing-api` with one output, `report`, at version 1; `checkout-web` beside it."""
    await _checkout(client)
    made = await a_ticket(project)
    await output(made, V1)
    return made


def _says_nothing_of(ticket: Ticket, answer: str) -> None:
    for secret in ticket.secrets:
        assert secret not in answer, f"a reader is told {secret!r}: {answer}"


async def _audited(action: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import AuditLog

    return [dict(row.payload) for row in await _rows(AuditLog, action=action)]


# ───────────────────────── a reader outside the project, and nothing else ─────────────────────────


async def test_a_reader_outside_the_project_reads_the_published_version_and_not_the_work_item(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """The first acceptance line, and the "nothing else" proof on every answer a reader gets: the artifact,
    the version, the content, the export and the listing, of an inline output and of a file."""
    owner = await enter(OWNER, projects={ticket.slug: "contributor"})
    reader = await enter(READER, **OUTSIDE)
    await file_output(ticket, store)
    assert (await reader.get(ticket.url())).status_code == 403, "the reader does not read the work item"
    assert (await reader.get(f"{API}/work-items/{ticket.id}")).status_code in (403, 404)

    made = await share(owner, ticket)
    assert made.status_code == 201, made.text
    body = made.json()
    head = body["artifact"]["id"]
    assert body["artifact"]["published_version"] == 1 and body["artifact"]["shared"] is True
    assert body["artifact"]["kept"] is True, "a shared output is kept, like any shared artifact"
    assert [g["display"] for g in body["grants"]["grants"]] and body["grants"]["published_version"] == 1
    await reads_it(reader, head, V1)
    deck = await shared(owner, ticket, READER, "deck")
    content = await reader.get(f"{API}/artifacts/{deck}/versions/1/content")
    assert content.status_code == 200 and content.content == DECK

    opened = (await reader.get(f"{API}/artifacts/{head}")).json()
    assert set(opened) == READER_KEYS | {"revision"} and opened["title"] == "report"
    revision = opened["revision"]
    assert revision["produced_by"] == {
        "run_id": "work-item",
        "stage": None,
        "attempt": None,
        "agent": None,
        "agent_version": None,
    }
    assert revision["storage_url"] is None and revision["digest"] == _digest(V1.encode())
    assert revision["provenance"] == {
        "sources": [
            {
                "kind": "platform",
                "ref": {"type": "artifact", "name": "report"},
                "label": "an output of a ticket: report",
                "label_key": "shell.artifacts.from.ticketOutput",
                "label_params": {"name": "report"},
                "restricted": False,
            }
        ],
        "truncated": False,
        "tainted": False,
    }
    listed = (await reader.get(f"{API}/me/artifacts/shared")).json()["items"]
    assert len(listed) == 2 and all(set(item) == READER_KEYS for item in listed)
    for path in (
        f"/artifacts/{head}",
        f"/artifacts/{deck}",
        f"/artifacts/{head}/versions/1",
        f"/artifacts/{deck}/versions/1",
        f"/artifacts/{head}/versions/1/content",
        f"/artifacts/{head}/versions/1/export?format=md",
        "/me/artifacts/shared",
        "/me/inbox",
    ):
        answered = await reader.get(f"{API}{path}")
        assert answered.status_code == 200, (path, answered.text)
        _says_nothing_of(ticket, answered.text + json.dumps(dict(answered.headers)))
    laid_out = await reader.get(f"{API}/artifacts/{head}/versions/1/export?format=docx")
    assert laid_out.status_code == 200
    with zipfile.ZipFile(io.BytesIO(laid_out.content)) as archive:
        inside = b"".join(archive.read(name) for name in archive.namelist()).decode("utf-8", "ignore")
    _says_nothing_of(ticket, inside + json.dumps(dict(laid_out.headers)))
    # What the reader was notified of is the artifact's address, and nothing of the work item.
    from tranibor_api.db.models import PersonalNotice

    notices = [row for row in await _rows(PersonalNotice) if row.kind == "artifact_shared"]
    assert {row.reference for row in notices} == {head, deck}
    _says_nothing_of(ticket, json.dumps([row.payload for row in notices]))
    # The work item stays closed to them, by every door.
    for path in (ticket.url(), ticket.url(end="/content"), f"{API}/work-items/{ticket.id}/artifacts"):
        assert (await reader.get(path)).status_code == 403


async def test_the_copy_is_the_owners_and_the_work_items_artifact_does_not_move(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """§14.1: a head owned by who shares, with the same content, type and digest, its bytes under its own
    key; the work item's rows and bytes are what they were."""
    from tranibor_api.db.models import ArtifactRecord

    owner = await enter(OWNER)
    await enter(READER, **OUTSIDE)
    await file_output(ticket, store)
    before = [(r.id, r.version, r.digest, r.storage_key) for r in await _rows(ArtifactRecord)]
    deck = await shared(owner, ticket, READER, "deck")
    (head,) = await copies()
    assert (head.id, head.name, head.source_work_item_id) == (deck, "deck", ticket.id)
    (copy,) = await _revisions(deck)
    (source,) = await _rows(ArtifactRecord, work_item_id=ticket.id, name="deck")
    assert (copy.type, copy.digest, copy.size, copy.source_version) == ("pptx", source.digest, source.size, 1)
    assert copy.work_item_id is None and copy.storage_key != source.storage_key
    assert copy.storage_key.startswith(f"orgs/{head.org_id}/people/{head.owner_user_id}/artifacts/{head.id}/")
    assert store.objects[copy.storage_key] == store.objects[source.storage_key]
    still = await _rows(ArtifactRecord, work_item_id=ticket.id)
    after = [(r.id, r.version, r.digest, r.storage_key) for r in still]
    assert sorted(after) == sorted(before)


# ───────────────────────── who may share ─────────────────────────


SHARERS: dict[str, tuple[dict[str, Any], int, str | None]] = {
    # who asks: their memberships, the answer, its code when the refusal is this route's own
    "a project member": ({"org_role": "viewer", "projects": {"billing-api": "contributor"}}, 201, None),
    "an organisation's reader": ({"org_role": "viewer"}, 201, None),
    "an administrator": ({"org_role": "org_admin"}, 201, None),
    "a member of the project only": (
        {"org_role": None, "projects": {"billing-api": "project_owner"}},
        403,
        "organisation_role_required",
    ),
    "a member of another project": (OUTSIDE, 403, None),
}


@pytest.mark.parametrize("who", sorted(SHARERS))
async def test_who_reads_the_work_item_shares_its_output_and_nobody_else(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, who: str
) -> None:
    shape, status, code = SHARERS[who]
    await enter(READER, **OUTSIDE)
    asking = await enter(OWNER, **shape)
    made = await share(asking, ticket)
    assert (made.status_code, made.json().get("code")) == (status, code), made.text
    read = await asking.get(ticket.url(end="/content"))
    if status == 201:
        assert read.status_code == 200
    else:
        # Whoever the content route refuses is refused here, with its own answer.
        assert code is not None or (read.status_code, read.json()["detail"]) == (403, made.json()["detail"])
        assert await copies() == [] and store.objects == {}


async def test_a_stranger_a_machine_and_nobody_signed_in_share_nothing(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope

    await enter(READER, **OUTSIDE)
    async with session_scope(orgs="*") as session:
        session.add(Organization(slug="acme", name="Acme"))
    stranger = await enter("stranger@acme.dev", org_role="org_admin", org="acme")
    refused, read = await share(stranger, ticket), await stranger.get(ticket.url(end="/content"))
    assert refused.status_code == read.status_code and refused.status_code in (403, 404)
    assert refused.json()["detail"] == read.json()["detail"], "the content route's own answer"

    robot = await enter("robot@northwind.dev", org_role="org_admin")
    async with session_scope(orgs="*") as session:
        await session.execute(update(User).where(User.email == "robot@northwind.dev").values(is_service=True))
    assert (await robot.get(ticket.url(end="/content"))).status_code == 200, "it reads the output"
    refused = await share(robot, ticket)
    assert (refused.status_code, refused.json()["code"]) == (403, "not_a_person"), refused.text
    listing = (await robot.get(f"{API}/work-items/{ticket.id}/artifacts")).json()
    assert listing["items"] and listing["my_shares"] == []

    transport = ASGITransport(app=client._transport.app)  # type: ignore[attr-defined]
    async with AsyncClient(transport=transport, base_url="http://test") as nobody:
        assert (await share(nobody, ticket)).status_code == 401
    assert await copies() == [] and store.objects == {}


async def test_whoever_the_mark_closes_the_work_item_to_cannot_share_it(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """The restricted mark's rule is the content route's (ADR 0114 §2): 404, as for a work item that does not
    exist. An administrator, who reads every base, reads the work item and confirms."""
    owner = await enter(OWNER, projects={ticket.slug: "project_owner"})
    await enter(READER, **OUTSIDE)
    await restricted_base(client, READER)
    await mark(ticket, "hr")
    refused = await share(owner, ticket, version=1, confirm_restricted=True)
    assert refused.status_code == 404 == (await owner.get(ticket.url(end="/content"))).status_code
    missing = await share(owner, Ticket("no-such-ticket", "", ""))
    assert missing.status_code == 404 and set(missing.json()) == set(refused.json())
    assert await copies() == []
    administrator = await enter(OTHER, org_role="org_admin")
    assert (await administrator.get(ticket.url(end="/content"))).status_code == 200
    asked = await share(administrator, ticket)
    assert (asked.status_code, asked.json()["code"]) == (409, "restricted_confirmation_required")


async def test_the_right_is_asked_again_at_every_share_and_every_publication(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """The owner stops reading the work item: what is published stays shared, and nothing more goes out of
    the ticket by any route. They still stop sharing and erase."""
    owner = await enter(OWNER, projects={ticket.slug: "contributor"})
    reader = await enter(READER, **OUTSIDE)
    other = await enter(OTHER, **OUTSIDE)
    await restricted_base(client, OWNER)
    await mark(ticket, "hr")
    head = await shared(owner, ticket, version=1, confirm_restricted=True)
    await output(ticket, V2)
    await grants_of_base(client)  # the owner is refused the base, hence the work item, from now on
    assert (await owner.get(ticket.url(end="/content"))).status_code == 404

    await reads_it(reader, head, V1)
    refused = {
        "share again": await share(owner, ticket, OTHER, version=1, confirm_restricted=True),
        "share the copy": await owner.post(
            f"{API}/artifacts/{head}/grants",
            json={"subject_type": "user", "subject": OTHER, "version": 1, "confirm_restricted": True},
        ),
        "publish the ticket's": await owner.post(
            f"{API}/artifacts/{head}/publish", json={"source_version": 2, "confirm_restricted": True}
        ),
        "publish the copy's": await owner.post(
            f"{API}/artifacts/{head}/publish", json={"version": 1, "confirm_restricted": True}
        ),
    }
    assert {what: (r.status_code, r.json().get("code")) for what, r in refused.items()} == {
        "share again": (404, None),
        "share the copy": (403, "source_not_readable"),
        "publish the ticket's": (403, "source_not_readable"),
        "publish the copy's": (403, "source_not_readable"),
    }
    await reads_nothing(other, head)
    assert [row.version for row in await _revisions(head)] == [1], "nothing more was copied"
    # The owner reads their copy; the ticket is no longer named to them.
    (mine,) = (await owner.get(f"{API}/me/artifacts")).json()["items"]
    assert mine["source"] == {
        "output": "report",
        "readable": False,
        "work_item_id": None,
        "key": None,
        "title": None,
        "project": None,
        "latest_version": None,
        "version": 1,
        "published_version": 1,
        "suspended": False,
    }
    (grant,) = (await owner.get(f"{API}/artifacts/{head}/grants")).json()["grants"]
    assert (await owner.delete(f"{API}/artifacts/{head}/grants/{grant['id']}")).status_code == 204
    await reads_nothing(reader, head)
    assert (await owner.delete(f"{API}/artifacts/{head}")).status_code == 204
    assert await copies() == []


# ───────────────────────── versions ─────────────────────────


async def test_a_later_version_of_the_ticket_is_read_once_its_owner_publishes_it(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    other = await enter(OTHER, **OUTSIDE)
    await output(ticket, V2)
    await output(ticket, V2 + "\nthird\n")
    head = await shared(owner, ticket, version=2)
    await reads_it(reader, head, V2)
    source = (await owner.get(f"{API}/artifacts/{head}")).json()["source"]
    assert source == {
        "output": "report",
        "readable": True,
        "work_item_id": ticket.id,
        "key": KEY,
        "title": TITLE,
        "project": ticket.slug,
        "latest_version": 3,
        "version": 2,
        "published_version": 2,
        "suspended": False,
    }
    # Another reader gets the version published, named or not; another version is another gesture.
    refused = await share(owner, ticket, OTHER, version=3)
    assert (refused.status_code, refused.json()["code"]) == (409, "already_published")
    assert refused.json()["published_version"] == 2 and refused.json()["artifact_id"] == head
    for ref, body in (("report@3", {}), ("report", {"version": 3})):
        assert (await share(owner, ticket, OTHER, ref, **body)).status_code == 409
    assert (await share(owner, ticket, OTHER)).status_code == 201
    assert (await share(owner, ticket, OTHER, "report@2")).status_code == 200, "asked again"
    await reads_it(other, head, V2)

    published = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 3})
    assert published.status_code == 200, published.text
    assert published.json()["published_version"] == 2, "the artifact's own number"
    assert published.json()["source"]["published_version"] == 3, "the ticket's"
    assert (await reader.get(f"{API}/artifacts/{head}/versions/1")).status_code == 404
    assert (await reader.get(f"{API}/artifacts/{head}/versions/2/content")).text.endswith("third\n")
    # Publishing an earlier one copies it again as the next revision: nothing is numbered back.
    back = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 1})
    assert back.json()["source"]["published_version"] == 1
    assert (await reader.get(f"{API}/artifacts/{head}")).json()["published_version"] == 3
    again = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 2})
    assert again.json()["published_version"] == 1, "a version already copied is not copied twice"
    assert [(row.version, row.source_version) for row in await _revisions(head)] == [(1, 2), (2, 3), (3, 1)]
    missing = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 9})
    assert missing.status_code == 404


async def test_one_artifact_per_person_ticket_and_output(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """A second share of the same output by the same person reuses their artifact, after every grant went too;
    another person's share is another artifact, and neither is told of the other's."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services.shared_outputs import shares_of
    from tranibor_contracts import Role

    owner = await enter(OWNER)
    colleague = await enter(OTHER)
    await enter(READER, **OUTSIDE)
    listing = f"{API}/work-items/{ticket.id}/artifacts"
    before = (await owner.get(listing)).json()
    assert before["my_shares"] == [] and before["org"] == "northwind", "whose members it may be shared with"
    head = await shared(owner, ticket)
    assert (await owner.get(listing)).json()["my_shares"] == [
        {"output": "report", "artifact_id": head, "published_version": 1, "suspended": False}
    ]
    seen = await colleague.get(listing)
    assert seen.json()["my_shares"] == [] and head not in seen.text, "never that another person shares it"
    theirs = await shared(colleague, ticket)
    assert theirs != head
    assert [m["artifact_id"] for m in (await owner.get(listing)).json()["my_shares"]] == [head]
    assert theirs not in (await owner.get(listing)).text
    # A machine account is told of no share, were it to carry the id of a person who made one.
    (held, _) = await copies()
    async with session_scope(orgs="*") as session:
        named = {"user_id": held.owner_user_id, "email": "", "org_roles": {"northwind": Role.VIEWER}}
        assert await shares_of(session, Principal(**named), ticket.id) != {}
        assert await shares_of(session, Principal(**named, kind="machine"), ticket.id) == {}

    (grant,) = (await owner.get(f"{API}/artifacts/{head}/grants")).json()["grants"]
    await owner.delete(f"{API}/artifacts/{head}/grants/{grant['id']}")
    assert (await owner.get(listing)).json()["my_shares"] == [], "shared with nobody: not shared"
    await output(ticket, V2)
    assert await shared(owner, ticket) == head
    assert [row.source_version for row in await _revisions(head)] == [1, 2]
    assert len(await copies()) == 2


async def test_a_share_names_one_version_and_confirms_a_named_one(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER)
    await enter(READER, **OUTSIDE)
    two = await share(owner, ticket, READER, "report@1", version=2)
    assert (two.status_code, two.json()["code"]) == (422, "versions_disagree")
    unnamed = await share(owner, ticket, confirm_restricted=True)
    assert (unnamed.status_code, unnamed.json()["code"]) == (422, "confirmation_names_no_version")
    assert (await share(owner, ticket, READER, "report@7")).status_code == 404
    assert (await share(owner, ticket, READER, "nothing")).status_code == 404
    assert await copies() == []
    head = await shared(owner, ticket, READER, "report@1")
    for body in ({}, {"version": 1, "source_version": 1}, {"source_version": 0}):
        refused = await owner.post(f"{API}/artifacts/{head}/publish", json=body)
        assert refused.status_code == 422, (body, refused.text)


async def test_only_a_copy_publishes_a_tickets_version_and_only_while_it_is_shared(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    written, _ = await _write(store, OWNER, "conv-1", content=V1)
    refused = await owner.post(f"{API}/artifacts/{written}/publish", json={"source_version": 1})
    assert (refused.status_code, refused.json()["code"]) == (422, "not_from_a_work_item")
    assert (await owner.get(f"{API}/artifacts/{written}")).json()["source"] is None

    head = await shared(owner, ticket)
    assert (
        await reader.post(f"{API}/artifacts/{head}/publish", json={"source_version": 1})
    ).status_code == 404
    (grant,) = (await owner.get(f"{API}/artifacts/{head}/grants")).json()["grants"]
    await owner.delete(f"{API}/artifacts/{head}/grants/{grant['id']}")
    await output(ticket, V2)
    unshared = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 2})
    assert (unshared.status_code, unshared.json()["code"]) == (409, "not_shared")
    assert [row.source_version for row in await _revisions(head)] == [1], "refused before it was copied"
    await setting("off")
    unshared = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 2})
    assert unshared.json()["code"] == "not_shared", "the reason the person can do something about"
    await setting("all")
    kept = await owner.delete(f"{API}/artifacts/{head}/keep")
    assert (kept.status_code, kept.json()["code"]) == (409, "from_a_work_item")


# ───────────────────────── restricted ─────────────────────────


async def test_an_output_of_a_marked_ticket_follows_the_rule_of_a_restricted_revision(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """The second acceptance line: the matrix of `artifacts.sharing`, and the confirmation that names the
    version and the base; nothing is copied by a refusal."""
    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    await restricted_base(client, OWNER)
    await mark(ticket, "hr")
    await output(ticket, V2)
    await file_output(ticket, store)
    written = dict(store.objects)

    for choice, code in (("off", "sharing_off"), ("not_restricted", "restricted_not_shared")):
        await setting(choice)
        for ref in ("report", "deck"):
            refused = await share(owner, ticket, READER, ref, version=1, confirm_restricted=True)
            assert (refused.status_code, refused.json()["code"]) == (403, code), refused.text
    await setting("all")
    unknown = await share(owner, ticket, "nobody@northwind.dev")
    assert (unknown.status_code, unknown.json()["code"]) == (422, "unknown_subject"), "before confirming"
    asked = await share(owner, ticket, READER, "deck")
    assert (asked.status_code, asked.json()["code"]) == (409, "restricted_confirmation_required")
    assert (asked.json()["version"], asked.json()["restricted_sources"]) == (1, ["Salary bands"])
    latest = await share(owner, ticket)
    assert latest.json()["version"] == 2, "the ticket's version the share would publish"
    assert await copies() == [] and store.objects == written, "a refusal copies nothing"

    head = await shared(owner, ticket, version=2, confirm_restricted=True)
    await reads_it(reader, head, V2)
    opened = (await reader.get(f"{API}/artifacts/{head}")).json()
    assert opened["restricted"] is True and opened["revision"]["provenance"]["sources"][0]["restricted"]
    _says_nothing_of(ticket, json.dumps(opened))
    assert "hr" not in json.dumps(opened["revision"]["provenance"]) and "Salary" not in json.dumps(opened)
    (audited,) = await _audited("artifact.share")
    assert audited["restricted_confirmed"] is True and audited["work_item"] == KEY
    await setting("not_restricted")
    await reads_nothing(reader, head)


async def test_a_ticket_marked_after_the_share_stops_the_reads_until_its_owner_confirms(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """ADR 0114 §1 covers what was written before the mark, and reads it as it is now: so does a copy. The
    owner confirms again, and the same content is published as a restricted revision."""
    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    other = await enter(OTHER, **OUTSIDE)
    head = await shared(owner, ticket)
    await reads_it(reader, head, V1)
    await restricted_base(client, OWNER)
    await mark(ticket, "hr")

    await reads_nothing(reader, head)
    (mine,) = (await owner.get(f"{API}/work-items/{ticket.id}/artifacts")).json()["my_shares"]
    assert mine == {"output": "report", "artifact_id": head, "published_version": 1, "suspended": True}
    assert (await owner.get(f"{API}/artifacts/{head}")).json()["source"]["suspended"] is True
    # Every gesture that would let it be read asks for the confirmation first, naming the base.
    for url, body in (
        (f"{API}/artifacts/{head}/publish", {"source_version": 1}),
        (f"{API}/artifacts/{head}/publish", {"version": 1}),
        (f"{API}/artifacts/{head}/grants", {"subject_type": "user", "subject": OTHER}),
        (ticket.url(end="/share"), {"subject_type": "user", "subject": OTHER}),
    ):
        asked = await owner.post(url, json=body)
        assert (asked.status_code, asked.json().get("code")) == (409, "restricted_confirmation_required")
        assert asked.json()["restricted_sources"] == ["Salary bands"] and asked.json()["version"] == 1
    await reads_nothing(reader, head)

    confirmed = await owner.post(
        f"{API}/artifacts/{head}/publish", json={"source_version": 1, "confirm_restricted": True}
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["source"]["suspended"] is False and confirmed.json()["restricted"] is True
    await reads_it(reader, head, V1, version=2)
    assert (await reader.get(f"{API}/artifacts/{head}")).json()["restricted"] is True
    assert [(r.version, r.source_version, r.restricted) for r in await _revisions(head)] == [
        (1, 1, False),
        (2, 1, True),
    ]
    # The revision of before the mark is never published again as if it were not restricted.
    old = await owner.post(f"{API}/artifacts/{head}/publish", json={"version": 1, "confirm_restricted": True})
    assert old.status_code == 200 and old.json()["published_version"] == 2
    await reads_nothing(other, head, 1, 2)


@pytest.mark.parametrize("by", ["the copy's own version", "a share of the ticket", "a share of the copy"])
async def test_every_confirmation_publishes_the_restricted_copy(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore, by: str
) -> None:
    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    await enter(OTHER, **OUTSIDE)
    await file_output(ticket, store)
    head = await shared(owner, ticket, READER, "deck")
    written = dict(store.objects)
    await restricted_base(client, OWNER)
    await mark(ticket, "hr")
    assert (await reader.get(f"{API}/artifacts/{head}")).status_code == 404
    named = {"version": 1, "confirm_restricted": True}
    if by == "the copy's own version":
        done = await owner.post(f"{API}/artifacts/{head}/publish", json=named)
    elif by == "a share of the ticket":
        done = await share(owner, ticket, OTHER, "deck", **named)
    else:
        done = await owner.post(
            f"{API}/artifacts/{head}/grants", json={"subject_type": "user", "subject": OTHER, **named}
        )
    assert done.status_code in (200, 201), done.text
    content = await reader.get(f"{API}/artifacts/{head}/versions/2/content")
    assert content.status_code == 200 and content.content == DECK, content.text
    assert store.objects == written, "the same bytes, under the same key"
    assert (await _audited("artifact.publish"))[-1]["restricted_confirmed"] is True


def test_the_one_function_closes_a_copy_whose_ticket_it_was_not_told_of() -> None:
    """What the door read of the work item's mark decides, and a door that read nothing closes the copy."""
    from tranibor_api.db.models import ArtifactGrant, ArtifactHead, ArtifactRecord
    from tranibor_api.rbac import Principal
    from tranibor_api.services.artifact_access import Access, Shared, readable
    from tranibor_contracts import Role

    bob = Principal(user_id="bob", email="bob@t.test", org_roles={"northwind": Role.VIEWER})
    of = {"id": "h", "org_id": "o1", "owner_user_id": "ann", "origin": "c", "name": "plan"}
    grant = ArtifactGrant(head_id="h", org_id="o1", owner_user_id="ann", subject_type="user", subject="bob")

    def reads(head: ArtifactHead, marked: bool | None, restricted: bool = False) -> Access | None:
        published = ArtifactRecord(head_id="h", version=1, restricted=restricted)
        shared = Shared("northwind", "all", [grant], published, owner_is_member=True, source_marked=marked)
        return readable(bob, head, shared)

    copy = ArtifactHead(**of, published_version=1, source_work_item_id="w")
    assert reads(copy, False) is Access.READER
    assert reads(copy, True) is None and reads(copy, True, restricted=True) is Access.READER
    assert reads(copy, None) is None and reads(copy, None, restricted=True) is None
    assert reads(ArtifactHead(**of, published_version=1), None) is Access.READER, "no ticket, no mark"


# ───────────────────────── integrity and bounds ─────────────────────────


async def test_an_altered_output_is_not_copied(enter: Enter, ticket: Ticket, store: FakeObjectStore) -> None:
    owner = await enter(OWNER)
    await enter(READER, **OUTSIDE)
    await file_output(ticket, store)
    (key,) = store.objects
    store.objects[key] = (b"PK\x03\x04 altered", store.objects[key][1])
    refused = await share(owner, ticket, READER, "deck")
    assert refused.status_code == 409 == (await owner.get(ticket.url("deck", "/content"))).status_code
    assert "digest" in refused.json()["detail"]
    assert await copies() == [] and list(store.objects) == [key]


async def test_what_no_copy_is_made_of_is_refused_with_its_reason(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import ArtifactRecord, Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import artifacts, person_artifacts

    owner = await enter(OWNER)
    await enter(READER, **OUTSIDE)
    await file_output(ticket, store)
    await output(ticket, "high", name="risk", types={"risk": "level"})
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, ticket.id)
        owning = await session.get(Project, ticket.project_id)
        handing = (await session.execute(select(User).where(User.email == OWNER))).scalar_one()
        assert item is not None and owning is not None
        stored = await artifacts.put_input_file(
            store, org_id=owning.org_id, work_item_id=item.id, name="brief", type_="text", data=b"a brief"
        )
        await artifacts.record_input_file(
            session, org_id=owning.org_id, item=item, stored=stored, person=handing.id
        )
        await session.execute(
            update(ArtifactRecord).where(ArtifactRecord.name == "risk").values(type="level")
        )
    written = dict(store.objects)
    expected = {"brief": "handed", "risk": "type"}
    for ref, code in expected.items():
        refused = await share(owner, ticket, READER, ref)
        assert (refused.status_code, refused.json()["code"]) == (422, code), refused.text
    # Said before what any share refuses: the organisation's setting would not be the reason.
    await setting("off")
    assert (await share(owner, ticket, READER, "risk")).json()["code"] == "type"
    assert (await share(owner, ticket, READER, "deck")).json()["code"] == "sharing_off"
    await setting("all")
    monkeypatch.setattr(person_artifacts, "MAX_REVISION_BYTES", len(DECK) - 1)
    refused = await share(owner, ticket, READER, "deck")
    assert (refused.status_code, refused.json()["code"]) == (422, "too_large"), refused.text
    await setting("off")
    assert (await share(owner, ticket, READER, "deck")).json()["code"] == "too_large"
    await setting("all")
    monkeypatch.undo()
    await shared(owner, ticket)
    monkeypatch.setattr(person_artifacts, "MAX_HEADS", 1)
    refused = await share(owner, ticket, READER, "deck")
    assert (refused.status_code, refused.json()["code"]) == (422, "too_many"), refused.text
    assert len(await copies()) == 1 and store.objects == written


async def test_a_share_that_fails_after_the_copy_leaves_no_bytes_behind(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.errors import conflict
    from tranibor_api.services import artifact_grants

    owner = await enter(OWNER)
    await enter(READER, **OUTSIDE)
    await file_output(ticket, store)
    written = dict(store.objects)

    async def fails(*_: Any, **__: Any) -> None:
        assert len(store.objects) == len(written) + 1, "the copy was written"
        raise conflict("too late")

    monkeypatch.setattr(artifact_grants, "share", fails)
    assert (await share(owner, ticket, READER, "deck")).status_code == 409
    assert store.objects == written and await copies() == []
    monkeypatch.undo()

    async def refuses(*_: Any, **__: Any) -> str:
        raise ObjectStoreError("no room")

    monkeypatch.setattr(store, "put", refuses)
    unstored = await share(owner, ticket, READER, "deck")
    assert unstored.status_code == 502 and "no room" not in unstored.text
    monkeypatch.undo()
    head = await shared(owner, ticket, READER, "deck")
    before = dict(store.objects)
    await file_output(ticket, store, DECK + b"more")

    async def publish_fails(*_: Any, **__: Any) -> None:
        raise conflict("too late")

    monkeypatch.setattr(artifact_grants, "publish", publish_fails)
    refused = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 2})
    assert refused.status_code == 409
    assert {key for key in store.objects if "/people/" in key} == {k for k in before if "/people/" in k}


async def test_a_share_writes_again_the_file_the_store_lost(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """A copy whose object is gone from the store is not answered 200 over nothing: the same share asked
    again, one more reader, a publication and a share after the last reader left each write it again, from
    the ticket's own file. An object that is there is left as it is; one the ticket lost too is said so."""
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    await enter(OTHER)
    await file_output(ticket, store)
    await file_output(ticket, store, DECK + b"2")
    (first, _) = store.objects
    head = await shared(owner, ticket, READER, "deck", version=1)
    (key,) = [each for each in store.objects if "/people/" in each]

    async def lost_then(status: int, gesture: Awaitable[Response]) -> None:
        store.forget(key)
        answered = await gesture
        assert answered.status_code == status, answered.text
        assert store.objects[key] == (DECK, store.objects[first][1])
        assert (await reader.get(f"{API}/artifacts/{head}/versions/1/content")).content == DECK

    # The latest version of the ticket is 2, and 1 is what its readers read: 1 is what is written again.
    await lost_then(200, share(owner, ticket, READER, "deck"))
    await lost_then(201, share(owner, ticket, OTHER, "deck"))
    await lost_then(200, owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 1}))
    grants = (await owner.get(f"{API}/artifacts/{head}/grants")).json()["grants"]
    for grant in grants:
        assert (await owner.delete(f"{API}/artifacts/{head}/grants/{grant['id']}")).status_code == 204
    await lost_then(201, share(owner, ticket, READER, "deck", version=1))
    assert [row.version for row in await _revisions(head)] == [1], "nothing was copied twice"

    puts = store.puts
    assert (await share(owner, ticket, READER, "deck")).status_code == 200 and store.puts == puts
    store.tamper(key, b"altered")
    assert (await share(owner, ticket, READER, "deck")).status_code == 200
    assert store.objects[key][0] == b"altered", "an altered object is refused to its readers, not replaced"
    store.forget(key)
    store.fail_next()
    unread = await share(owner, ticket, READER, "deck")
    assert unread.status_code == 502, unread.text
    there = store.objects[first]
    store.forget(first)
    refused = await share(owner, ticket, OTHER, "deck")
    assert refused.status_code == 409 and key not in store.objects, refused.text
    # The ticket lost that version, and gave its number to another content: that one is not the copy's.
    store.objects[first] = there
    async with session_scope(orgs="*") as session:
        of_the_ticket = ArtifactRecord.work_item_id == ticket.id
        await session.execute(delete(ArtifactRecord).where(of_the_ticket, ArtifactRecord.version == 1))
    gone = await share(owner, ticket, OTHER, "deck")
    assert gone.status_code == 409 and "does not hold that version" in gone.text, gone.text
    async with session_scope(orgs="*") as session:
        await session.execute(update(ArtifactRecord).where(of_the_ticket).values(version=1))
    other = await share(owner, ticket, OTHER, "deck")
    assert other.status_code == 409 and key not in store.objects, other.text


# ───────────────────────── what is erased is not left in a copy ─────────────────────────


async def _erase_copies(store: FakeObjectStore, **what: Any) -> tuple[int, int, int, int]:
    """What went: heads, revisions, files and grants."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    async with session_scope(orgs="*") as session:
        gone = await person_artifacts.erase_copies(session, store, why="erased", **what)
        return gone.heads, gone.revisions, gone.files, gone.grants


async def test_the_erasure_of_a_tickets_artifacts_takes_every_copy_of_them(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """The path of an erasure by subject, by user, and by retention of a task: `_delete_artifacts`."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.task_erasure import _delete_artifacts

    owner, colleague = await enter(OWNER), await enter(OTHER)
    reader = await enter(READER, **OUTSIDE)
    await file_output(ticket, store)
    written, _ = await _write(store, OWNER, "conv-1", "notes", type_="pptx", data=DECK)
    heads = [await shared(owner, ticket), await shared(owner, ticket, READER, "deck")]
    heads.append(await shared(colleague, ticket, READER, "deck"))
    async with session_scope(orgs="*") as session:
        assert await _delete_artifacts(session, [ticket.id]) == 2, "the ticket's own rows are what it counts"
    assert await copies() == []
    for head in heads:
        await reads_nothing(reader, head)
        assert (await owner.get(f"{API}/artifacts/{head}")).status_code == 404
    (kept,) = store.objects
    assert written in kept, "what an assistant wrote for the person is untouched"
    assert len(await _audited("artifact.erase")) == 3


async def test_the_copies_of_one_revision_are_erased_and_the_others_stay(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    await file_output(ticket, store)
    await file_output(ticket, store, DECK + b"2")
    head = await shared(owner, ticket, READER, "deck", version=1)
    await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 2})
    assert await _erase_copies(store, revisions=[(ticket.id, "deck", 7), (ticket.id, "report", 1)]) == (
        0,
        0,
        0,
        0,
    )
    assert await _erase_copies(store, revisions=[(ticket.id, "deck", 1)]) == (0, 1, 1, 0)
    assert (await reader.get(f"{API}/artifacts/{head}/versions/2/content")).content == DECK + b"2"
    assert [row.source_version for row in await _revisions(head)] == [2]
    assert len([key for key in store.objects if "/people/" in key]) == 1

    await file_output(ticket, store, DECK + b"3")
    await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 3})
    assert await _erase_copies(store, revisions=[(ticket.id, "deck", 3)]) == (0, 1, 1, 0)
    await reads_nothing(reader, head, 2, 3)
    (mine,) = (await owner.get(f"{API}/work-items/{ticket.id}/artifacts")).json()["my_shares"]
    assert mine["published_version"] is None, "the published one went: nothing is read until a publish"
    (row,) = await copies()
    assert row.published_version is None, "a later copy takes the number again: it is not published by it"
    again = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 2})
    assert again.status_code == 200 and (await reader.get(f"{API}/artifacts/{head}")).status_code == 200
    assert await _erase_copies(store, revisions=[(ticket.id, "deck", 2)]) == (1, 1, 1, 1)
    assert await copies() == [], "a head left with no revision goes whole"
    assert [key for key in store.objects if "/people/" in key] == []


async def test_a_store_that_refuses_erases_nothing(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services.person_artifacts import BytesNotErasedError

    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    await file_output(ticket, store)
    head = await shared(owner, ticket, READER, "deck")

    async def refuses(key: str) -> None:
        raise ObjectStoreError("down")

    monkeypatch.setattr(store, "delete", refuses)
    with pytest.raises(BytesNotErasedError):
        await _erase_copies(store, work_items=[ticket.id])
    with pytest.raises(BytesNotErasedError):
        await _erase_copies(store, revisions=[(ticket.id, "deck", 1)])
    assert (await reader.get(f"{API}/artifacts/{head}/versions/1/content")).content == DECK


@pytest.mark.parametrize("what", ["the work item", "the project"])
async def test_a_deleted_ticket_leaves_no_copy_to_read(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, what: str
) -> None:
    """The row of the work item, or of its project, deleted in the database by whatever path: the foreign
    key takes the copies."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope

    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    head = await shared(owner, ticket)
    await reads_it(reader, head, V1)
    async with session_scope(orgs="*") as session:
        if what == "the work item":
            await session.execute(delete(WorkItem).where(WorkItem.id == ticket.id))
        else:
            await session.execute(delete(Project).where(Project.id == ticket.project_id))
    await reads_nothing(reader, head)
    assert (await owner.get(f"{API}/artifacts/{head}")).status_code == 404
    assert await copies() == [] and await _revisions(head) == []


async def test_removing_an_imported_history_erases_the_copies_and_their_bytes(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one path that deletes work items today (ADR 0216): the rows of a copy would go with its work item,
    and its bytes would stay in the store."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await file_output(ticket, store)
    before = set(store.objects)
    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    head = await shared(owner, ticket, READER, "deck")
    copied = set(store.objects) - before
    assert len(copied) == 1
    async with session_scope(orgs="*") as session:
        await session.execute(update(WorkItem).where(WorkItem.id == ticket.id).values(imported=True))
    monkeypatch.setenv("TRANIBOR_DEMO_HISTORY_IMPORT", "1")
    reset_settings_cache()
    try:
        removed = await client.delete(f"{API}/projects/{ticket.project_id}/demo-history")
    finally:
        monkeypatch.undo()
        reset_settings_cache()
    assert removed.status_code == 200 and removed.json()["work_items"] == 1, removed.text
    await reads_nothing(reader, head)
    assert await copies() == [] and not copied & set(store.objects)


# ───────────────────────── what is written of it ─────────────────────────


async def test_a_share_and_a_publication_leave_a_row_that_names_the_ticket_and_no_content(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER)
    await enter(READER, **OUTSIDE)
    head = await shared(owner, ticket)
    assert (await share(owner, ticket)).status_code == 200
    (row,) = await _audited("artifact.share")
    assert (row["name"], row["work_item"], row["work_item_id"]) == ("report", KEY, ticket.id)
    assert (row["version"], row["source_version"], row["published"]) == (1, 1, True)
    await output(ticket, V2)
    await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 2})
    (moved,) = await _audited("artifact.publish")
    assert (moved["version"], moved["source_version"], moved["work_item"]) == (2, 2, KEY)
    assert "MARMOTFALCON" not in json.dumps([row, moved])


async def test_an_output_of_the_persons_own_space_is_shared_and_read(
    enter: Enter, store: FakeObjectStore, project: dict[str, Any], client: AsyncClient
) -> None:
    """A task of one's personal space (ADR 0159): the database shows the work item to its owner only, and a
    reader's request still knows whether it is marked."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.personal_spaces import personal_space

    await _checkout(client)
    owner = await enter(OWNER)
    reader = await enter(READER, **OUTSIDE)
    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == OWNER))).scalar_one()
        space = await personal_space(session, org, user)
        own = {"id": space.id, "slug": space.slug}
    ticket = await a_ticket(own)
    await output(ticket, V1)
    head = await shared(owner, ticket)
    await reads_it(reader, head, V1)
    _says_nothing_of(ticket, (await reader.get(f"{API}/artifacts/{head}")).text)
    await mark(ticket, "hr")
    await reads_nothing(reader, head)
