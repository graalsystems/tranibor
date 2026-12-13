# SPDX-License-Identifier: Apache-2.0
"""A person keeps an artifact (S95-04, ADR 0295 §6).

`PUT /artifacts/{id}/keep` sets `kept_at` once, `DELETE /artifacts/{id}/keep` clears it: the owner's gesture
alone, one audit row per real change and none for a repeated call. An artifact nobody kept is erased with its
discussion, bytes first; a kept one is still read, exported and listed after it, with what it was made from.
Stopping to keep an artifact whose discussion is gone is refused: it would belong to nothing. The whole module
runs a second time on PostgreSQL under row-level security (`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_core import utcnow

from .conftest import SUITE_ON_POSTGRES
from .egress_support import as_person
from .kits.conversations import ME, _open
from .test_agent_sessions import _agent

API = "/api/v1"
PLAN = "# Launch plan\n\nShip on the first Tuesday of MARMOTKESTREL.\n"
NOTES = "# Notes\n\nNothing anyone kept.\n"
DECK = b"PK\x03\x04" + b"slides" * 50
REPORT = b"%PDF-1.7 " + b"kept pages" * 40
DEV = "dev@northwind.dev"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
#: What the kept revision was made from: references, as `artifact_provenance.snapshot` records them.
MADE_FROM = {
    "sources": [
        {
            "kind": "web",
            "ref": {"host": "example.org"},
            "label": "example.org",
            "label_key": None,
            "label_params": None,
            "restricted": False,
        }
    ],
    "truncated": False,
    "tainted": True,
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
    artifact_exports.CACHE.clear()


async def _ids(email: str) -> tuple[str, str]:
    """(organisation id, user id)."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        return organisation.id, user.id


async def _write(store: FakeObjectStore, email: str, origin: str, name: str = "plan", **what: Any) -> str:
    """Writes one revision as the assistant's tools do; the head's id."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    org_id, user_id = await _ids(email)
    what.setdefault("type_", "markdown")
    async with session_scope(orgs="*") as session:
        head, _ = await person_artifacts.write_revision(
            session, store, org_id=org_id, owner_user_id=user_id, origin=origin, name=name, **what
        )
        return head.id


async def _rows(model: Any, **where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        query = select(model)
        for key, value in where.items():
            query = query.where(getattr(model, key) == value)
        return list((await session.execute(query)).scalars())


async def _audited(*actions: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(AuditLog).where(AuditLog.action.in_(actions)).order_by(AuditLog.ts, AuditLog.id)
        )
        return list(found.scalars())


async def _heads() -> list[str]:
    from tranibor_api.db.models import ArtifactHead

    return sorted(head.id for head in await _rows(ArtifactHead))


async def _listed(client: AsyncClient, **query: Any) -> list[dict[str, Any]]:
    read = await client.get(f"{API}/me/artifacts", params=query)
    assert read.status_code == 200, read.text
    items: list[dict[str, Any]] = read.json()["items"]
    return items


# ───────────────────────── the gesture ─────────────────────────


async def test_the_owner_keeps_an_artifact_once_and_a_second_call_changes_nothing(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    _, user_id = await _ids(admin)
    plan = await _write(store, admin, "conv-1", content=PLAN, layout="document", title="Launch plan")
    later = await _write(store, admin, "conv-1", "notes", content=NOTES)
    (before,) = [item for item in await _listed(client) if item["id"] == plan]
    assert (before["kept"], before["kept_at"]) == (False, None)

    kept = await client.put(f"{API}/artifacts/{plan}/keep")
    assert kept.status_code == 200, kept.text
    head = kept.json()
    assert (head["id"], head["kept"], head["version"], head["layout"]) == (plan, True, 1, "document")
    assert head["kept_at"] is not None
    assert head["updated_at"] == before["updated_at"], "keeping is not writing: its last write stays"
    assert [item["id"] for item in await _listed(client)] == [later, plan], "and so does the listing's order"

    again = await client.put(f"{API}/artifacts/{plan}/keep")
    assert again.status_code == 200 and again.json()["kept_at"] == head["kept_at"], "the first date stays"
    read = (await client.get(f"{API}/artifacts/{plan}")).json()
    assert (read["kept"], read["kept_at"]) == (True, head["kept_at"])

    (row,) = await _audited("artifact.keep", "artifact.unkeep")
    assert (row.action, row.actor_id, row.target_type, row.target_id) == (
        "artifact.keep",
        user_id,
        "artifact",
        plan,
    )
    assert row.payload == {"name": "plan", "origin": "conv-1"}, "the head, and no content"
    assert "MARMOTKESTREL" not in str(row.payload) and "Launch plan" not in str(row.payload)


async def test_the_owner_stops_keeping_while_the_discussion_exists(
    client: AsyncClient, admin: str, project: dict[str, Any], store: FakeObjectStore
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    plan = await _write(store, admin, conversation, content=PLAN)

    never = await client.delete(f"{API}/artifacts/{plan}/keep")
    assert never.status_code == 200 and never.json()["kept"] is False, "not kept: answered as it is"
    assert await _audited("artifact.keep", "artifact.unkeep") == []

    assert (await client.put(f"{API}/artifacts/{plan}/keep")).json()["kept"] is True
    released = await client.delete(f"{API}/artifacts/{plan}/keep")
    assert released.status_code == 200, released.text
    assert (released.json()["kept"], released.json()["kept_at"]) == (False, None)
    assert (await client.delete(f"{API}/artifacts/{plan}/keep")).status_code == 200
    assert [row.action for row in await _audited("artifact.keep", "artifact.unkeep")] == [
        "artifact.keep",
        "artifact.unkeep",
    ], "one row per real change, none for the repeated call"
    (_, unkept) = await _audited("artifact.keep", "artifact.unkeep")
    assert unkept.target_id == plan and unkept.payload == {"name": "plan", "origin": conversation}

    # No longer kept, it goes with its discussion again.
    assert (await client.delete(f"{ME}/{conversation}")).status_code == 204
    assert await _heads() == [] and (await client.get(f"{API}/artifacts/{plan}")).status_code == 404


async def test_another_member_and_an_administrator_get_404_and_change_nothing(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    """`client` is an organisation administrator; the artifact is a contributor's."""
    async with as_person(client, DEV, "contributor") as owner:
        head = await _write(store, DEV, "conv-dev", content=PLAN)
        kept = await _write(store, DEV, "conv-dev", "kept", content=NOTES)
        assert (await owner.put(f"{API}/artifacts/{kept}/keep")).status_code == 200
        async with as_person(client, "viewer@northwind.dev", "viewer") as member:
            for person in (client, member):
                refused = await person.put(f"{API}/artifacts/{head}/keep")
                assert refused.status_code == 404, refused.text
                assert (await person.delete(f"{API}/artifacts/{kept}/keep")).status_code == 404
                assert (await person.put(f"{API}/artifacts/nope/keep")).status_code == 404
                for query in ({}, {"kept": "true"}, {"kept": "false"}):
                    assert await _listed(person, **query) == []
        mine = {item["id"]: item["kept"] for item in await _listed(owner)}
        assert mine == {head: False, kept: True}, "the refusals changed nothing"
    assert [row.target_id for row in await _audited("artifact.keep", "artifact.unkeep")] == [kept]


async def test_a_reader_would_not_keep_it_either(
    client: AsyncClient, admin: str, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sharing (S95-06) widens who READS a head. With the one function answering yes to everyone, another
    member reads it and still does not keep it nor stop keeping it: that is its owner's."""
    from tranibor_api.services import artifact_access

    async with as_person(client, DEV, "contributor") as owner:
        head = await _write(store, DEV, "conv-dev", content=PLAN)
        kept = await _write(store, DEV, "conv-dev", "kept", content=NOTES)
        assert (await owner.put(f"{API}/artifacts/{kept}/keep")).status_code == 200
        monkeypatch.setattr(artifact_access, "readable", lambda principal, head: True)
        # On PostgreSQL the policy of `artifact_heads` hides it from them before the function is asked.
        read = await client.get(f"{API}/artifacts/{head}")
        assert read.status_code == (404 if SUITE_ON_POSTGRES else 200), "a reader, by hypothesis"
        assert (await client.put(f"{API}/artifacts/{head}/keep")).status_code == 404
        assert (await client.delete(f"{API}/artifacts/{kept}/keep")).status_code == 404
        monkeypatch.undo()
        mine = {item["id"]: item["kept"] for item in await _listed(owner)}
        assert mine == {head: False, kept: True}
    assert len(await _audited("artifact.keep", "artifact.unkeep")) == 1


def test_only_the_owner_owns_whatever_the_role() -> None:
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.rbac import Principal
    from tranibor_api.services.artifact_access import owns
    from tranibor_contracts import Role

    head = ArtifactHead(id="h", org_id="o", owner_user_id="ann", origin="c", name="plan")
    assert owns(Principal(user_id="ann", email="ann@t.test"), head)
    assert not owns(Principal(user_id="bob", email="b@t.test", org_roles={"northwind": Role.ORG_ADMIN}), head)
    assert not owns(Principal(user_id="", email=""), head)


async def test_stopping_to_keep_an_artifact_whose_discussion_is_gone_is_refused(
    client: AsyncClient, admin: str, project: dict[str, Any], store: FakeObjectStore
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    plan = await _write(store, admin, conversation, content=PLAN)
    assert (await client.put(f"{API}/artifacts/{plan}/keep")).status_code == 200
    assert (await client.delete(f"{ME}/{conversation}")).status_code == 204

    refused = await client.delete(f"{API}/artifacts/{plan}/keep")
    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    assert "no longer exists" in detail and "erase it" in detail and f"DELETE /artifacts/{plan}" in detail
    head = (await client.get(f"{API}/artifacts/{plan}")).json()
    assert head["kept"] is True and head["origin_exists"] is False, "still kept: it belongs to its owner"
    assert [row.action for row in await _audited("artifact.keep", "artifact.unkeep")] == ["artifact.keep"]

    # An origin that never named a discussion is the same case.
    orphan = await _write(store, admin, "conv-nowhere", content=NOTES)
    not_kept = await client.delete(f"{API}/artifacts/{orphan}/keep")
    assert not_kept.status_code == 200 and not_kept.json()["kept"] is False, "nothing to refuse: not kept"
    assert (await client.put(f"{API}/artifacts/{orphan}/keep")).status_code == 200
    assert (await client.delete(f"{API}/artifacts/{orphan}/keep")).status_code == 409

    # What the refusal tells the person to do.
    assert (await client.delete(f"{API}/artifacts/{plan}")).status_code == 204
    assert await _heads() == [orphan]


# ───────────────────────── the listing ─────────────────────────


async def test_the_listing_filters_on_kept_and_says_whether_the_discussion_exists(
    client: AsyncClient, admin: str, project: dict[str, Any], store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    await _agent(client)
    here = await _open("northwind", admin)
    gone = await _open("northwind", admin)
    a = await _write(store, admin, here, "a", content="# a\n")
    b = await _write(store, admin, here, "b", content="# b\n")
    c = await _write(store, admin, gone, "c", content="# c\n")
    d = await _write(store, admin, gone, "d", content="# d\n")
    for head in (a, c, d):
        assert (await client.put(f"{API}/artifacts/{head}/keep")).status_code == 200
    assert (await client.delete(f"{ME}/{gone}")).status_code == 204

    everything = await _listed(client)
    assert [(i["name"], i["kept"], i["origin_exists"]) for i in everything] == [
        ("d", True, False),
        ("c", True, False),
        ("b", False, True),
        ("a", True, True),
    ], "unset, every one as before: the last written first"
    assert [i["name"] for i in await _listed(client, kept="true")] == ["d", "c", "a"]
    assert [i["name"] for i in await _listed(client, kept="false")] == ["b"]
    assert [i["name"] for i in await _listed(client, kept="true", conversation=here)] == ["a"]
    assert all(i["kept_at"] for i in await _listed(client, kept="true"))

    first = (await client.get(f"{API}/me/artifacts", params={"kept": "true", "limit": 2})).json()
    assert [i["name"] for i in first["items"]] == ["d", "c"] and first["meta"]["has_more"] is True
    rest = (
        await client.get(
            f"{API}/me/artifacts",
            params={"kept": "true", "limit": 2, "cursor": first["meta"]["next_cursor"]},
        )
    ).json()
    assert [i["name"] for i in rest["items"]] == ["a"] and rest["meta"]["has_more"] is False
    assert (await client.get(f"{API}/me/artifacts", params={"kept": "perhaps"})).status_code == 422

    # An origin that names a session which is not a discussion names nothing Ask opens.
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, here)
        assert record is not None
        record.kind = "session"
    assert {i["name"]: i["origin_exists"] for i in await _listed(client, conversation=here)} == {
        "a": False,
        "b": False,
    }
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, here)
        assert record is not None
        record.kind = "conversation"

    # An origin that names a discussion of someone else's names nothing its owner can open.
    async with as_person(client, DEV, "contributor") as other:
        theirs = await _write(store, DEV, here, "theirs", content="# theirs\n")
        (seen,) = await _listed(other)
        assert (seen["id"], seen["origin_exists"]) == (theirs, False), "the discussion is not theirs"
    assert b not in {i["id"] for i in await _listed(client, kept="true")}


# ───────────────────────── erased with its discussion, unless kept ─────────────────────────


async def _a_discussion_with_kept_and_not_kept(
    client: AsyncClient, store: FakeObjectStore, admin: str
) -> dict[str, str]:
    """One discussion that wrote four artifacts: a Markdown one and a file the person kept, a Markdown one
    and a file nobody kept. The kept Markdown records what it was made from."""
    conversation = await _open("northwind", admin)
    ids = {
        "conversation": conversation,
        "plan": await _write(
            store,
            admin,
            conversation,
            content=PLAN,
            layout="document",
            title="Launch plan",
            provenance=MADE_FROM,
            restricted=True,
        ),
        "report": await _write(store, admin, conversation, "report", type_="pdf", data=REPORT),
        "notes": await _write(store, admin, conversation, "notes", content=NOTES),
        "deck": await _write(store, admin, conversation, "deck", type_="pptx", data=DECK),
    }
    for kept in ("plan", "report"):
        assert (await client.put(f"{API}/artifacts/{ids[kept]}/keep")).status_code == 200
    assert len(store.objects) == 2
    # An export of the one nobody kept was asked for: this process holds its rendered bytes for a while.
    assert (await _exported(client, ids["notes"])).status_code == 200
    return ids


async def _exported(client: AsyncClient, head: str) -> Any:
    return await client.get(f"{API}/artifacts/{head}/versions/1/export", params={"format": "docx"})


async def _nothing_went(client: AsyncClient, store: FakeObjectStore, ids: dict[str, str]) -> None:
    """The store refused: no row went ahead of its bytes, and the discussion is still there."""
    from tranibor_api.db.models import AgentSessionRecord, ArtifactRecord

    assert await _heads() == sorted(ids[name] for name in ("plan", "report", "notes", "deck"))
    assert len(await _rows(ArtifactRecord)) == 4 and len(store.objects) == 2
    assert [row.id for row in await _rows(AgentSessionRecord, kind="conversation")] == [ids["conversation"]]
    assert await _audited("artifact.erase") == []


async def _only_the_kept_are_left(
    client: AsyncClient, store: FakeObjectStore, ids: dict[str, str], *, why: str
) -> None:
    """After the discussion went: the two nobody kept lost their rows and their bytes, the two kept are
    read, exported and listed, with what they were made from."""
    from tranibor_api.db.models import AgentSessionRecord, ArtifactRecord

    plan, report, notes, deck = (ids[name] for name in ("plan", "report", "notes", "deck"))
    assert await _rows(AgentSessionRecord, kind="conversation") == [], "the discussion is erased"
    assert await _heads() == sorted([plan, report])
    assert sorted(row.head_id for row in await _rows(ArtifactRecord)) == sorted([plan, report])
    assert [key.split("/")[5] for key in store.objects] == [report], "the bytes nobody kept are gone"
    erased = {row.target_id: row.payload["why"] for row in await _audited("artifact.erase")}
    assert erased == {notes: why, deck: why}, "one audit row per artifact erased, none for a kept one"
    for gone in (notes, deck):
        assert (await client.get(f"{API}/artifacts/{gone}")).status_code == 404
        assert (await client.get(f"{API}/artifacts/{gone}/versions/1/content")).status_code == 404
    assert (await _exported(client, notes)).status_code == 404, "its export is served to no one any more"

    # Read: the head, the revision with its provenance, its content checked against its digest.
    head = (await client.get(f"{API}/artifacts/{plan}")).json()
    assert (head["kept"], head["origin"], head["origin_exists"]) == (True, ids["conversation"], False)
    assert (head["title"], head["layout"], head["version"], head["restricted"]) == (
        "Launch plan",
        "document",
        1,
        True,
    )
    revision = (await client.get(f"{API}/artifacts/{plan}/versions/1")).json()
    assert revision["provenance"] == MADE_FROM and revision["restricted"] is True, "its provenance is intact"
    assert revision["produced_by"]["run_id"] == f"assistant:{ids['conversation']}"
    content = await client.get(f"{API}/artifacts/{plan}/versions/1/content")
    assert content.status_code == 200 and content.text == PLAN
    file = await client.get(f"{API}/artifacts/{report}/versions/1/content")
    assert file.status_code == 200 and file.content == REPORT, "a kept file's bytes are still served"
    # Exported: laid out from the revision, now that no discussion holds it.
    exported = await client.get(f"{API}/artifacts/{plan}/versions/1/export", params={"format": "docx"})
    assert exported.status_code == 200, exported.text
    assert exported.headers["content-type"] == DOCX and exported.content[:2] == b"PK"
    assert "Launch%20plan.docx" in exported.headers["Content-Disposition"]
    # Listed: on the page of what the person kept.
    listed = await _listed(client, kept="true")
    assert sorted(item["id"] for item in listed) == sorted([plan, report])
    assert all(item["origin_exists"] is False for item in listed)
    assert await _listed(client, kept="false") == []
    assert await _listed(client, conversation=ids["conversation"], kept="true") == listed


async def test_deleting_the_discussion_erases_what_nobody_kept_bytes_first_and_leaves_the_kept(
    client: AsyncClient, admin: str, project: dict[str, Any], store: FakeObjectStore
) -> None:
    await _agent(client)
    ids = await _a_discussion_with_kept_and_not_kept(client, store, admin)

    store.fail_next("delete refused")  # the one file nobody kept
    refused = await client.delete(f"{ME}/{ids['conversation']}")
    assert refused.status_code == 502, refused.text
    await _nothing_went(client, store, ids)

    assert (await client.delete(f"{ME}/{ids['conversation']}")).status_code == 204
    await _only_the_kept_are_left(client, store, ids, why="conversation deleted")


async def test_the_retention_loop_erases_what_nobody_kept_bytes_first_and_leaves_the_kept(
    client: AsyncClient, admin: str, project: dict[str, Any], store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.assistant_retention import purge_conversations

    await _agent(client)
    ids = await _a_discussion_with_kept_and_not_kept(client, store, admin)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, ids["conversation"])
        assert record is not None
        record.retention_until = utcnow() - timedelta(days=1)

    store.fail_next("delete refused")
    async with session_scope(orgs=ALL_ORGS) as session:
        assert await purge_conversations(session, utcnow()) == 0, "the pass keeps what the store refused"
    await _nothing_went(client, store, ids)

    async with session_scope(orgs=ALL_ORGS) as session:
        assert await purge_conversations(session, utcnow()) == 1, "the next pass tries again"
    await _only_the_kept_are_left(client, store, ids, why="retention")
