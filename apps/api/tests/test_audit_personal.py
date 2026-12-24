# SPDX-License-Identifier: Apache-2.0
"""Personal use leaves a row per gesture, never a word of it, and only its person learns who it was; team
totals withhold what is about fewer than five people (ADR 0359)."""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core import utcnow

from .agent_scopes_kit import add_member
from .kits.assistant_memory import _agent, _assistant, offline  # noqa: F401
from .kits.assistant_rights import _as
from .kits.conversations import ME, _open
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ADMIN = "admin@northwind.dev"
MEMBER = "member@northwind.dev"
ORG = "/api/v1/orgs/northwind"
SECRET = "Severance of a colleague"


async def _rows(*actions: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        query = select(AuditLog).where(AuditLog.action.in_(actions)).order_by(AuditLog.ts, AuditLog.id)
        found = list((await session.execute(query)).scalars())
        for row in found:
            session.expunge(row)
        return found


async def _user_id(email: str) -> str:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (await session.execute(select(User.id).where(User.email == email))).scalar_one()


async def test_a_discussion_s_gestures_leave_ids_and_never_its_words(
    client: AsyncClient, admin: str, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _agent(client)
    conversation = await _open("northwind", ADMIN)
    renamed = await client.patch(f"{ME}/{conversation}", json={"title": SECRET, "pinned": True})
    assert renamed.status_code == 200, renamed.text
    changed = await client.patch(f"{ME}/{conversation}", json={"model": "platform/strong"})
    assert changed.status_code == 200, changed.text

    async def _cancelled(*_: Any, **__: Any) -> bool:
        return True

    monkeypatch.setattr("tranibor_api.routers.conversations.cancel_turn", _cancelled)
    assert (await client.post(f"{ME}/{conversation}/cancel")).status_code == 200
    assert (await client.delete(f"{ME}/{conversation}")).status_code == 204

    rows = await _rows(
        "conversation.create", "conversation.model", "conversation.stop", "conversation.delete"
    )
    assert [r.action for r in rows] == [
        "conversation.create",
        "conversation.model",
        "conversation.stop",
        "conversation.delete",
    ], "one row per gesture, none for the rename or the pin"
    assert {(r.target_type, r.target_id, r.actor_id) for r in rows} == {
        ("conversation", conversation, await _user_id(ADMIN))
    }
    assert all(r.org_id for r in rows)
    assert rows[1].payload == {"chosen": "platform/strong", "model": "platform/strong"}
    assert SECRET not in str([r.payload for r in rows])


async def test_only_its_person_learns_who_made_a_personal_gesture(
    app: Any, client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    await _agent(client)
    await add_member(client, MEMBER, "contributor")
    await (await _as(app, MEMBER)).aclose()
    theirs = await _open("northwind", MEMBER)
    mine = await _open("northwind", ADMIN)
    member = await _user_id(MEMBER)
    client = await _as(app, ADMIN)

    async def listed(**params: str) -> dict[str, dict[str, Any]]:
        answer = await client.get("/api/v1/audit", params={"limit": 200, **params})
        assert answer.status_code == 200, answer.text
        return {e["target_id"]: e for e in answer.json()["items"] if e["action"] == "conversation.create"}

    rows = await listed()
    assert rows[mine]["actor_email"] == ADMIN and rows[mine]["actor_withheld"] is False
    hidden = rows[theirs]
    assert hidden["actor_withheld"] is True
    assert (hidden["actor_id"], hidden["actor_email"], hidden["actor_name"]) == (None, None, None)
    one = (await client.get(f"/api/v1/audit/{hidden['id']}")).json()
    assert one["actor_withheld"] is True and one["actor_id"] is None
    assert member not in str(hidden) and MEMBER not in str(one)

    for actor in (MEMBER, member):
        assert theirs not in await listed(actor=actor), "the filter would otherwise say who it was"
    assert mine in await listed(actor=ADMIN)
    assert theirs not in await listed(person=member), "nor does what a member's page links to"
    assert mine in await listed(person=await _user_id(ADMIN))

    profile = await client.get(f"{ORG}/members/{member}/profile")
    assert profile.status_code == 200, profile.text
    page = profile.json()
    assert page["administration"]["audit"], "the page does show the rows that are not personal"
    assert theirs not in str(page), "the page of one person says nothing of their personal gestures"
    assert (await _rows("conversation.create"))[0].actor_id == member, "the chain keeps the actor"


async def test_neither_the_search_nor_the_file_says_who_made_a_personal_gesture(
    app: Any, client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    await _agent(client)
    await add_member(client, MEMBER, "contributor")
    await (await _as(app, MEMBER)).aclose()
    theirs = await _open("northwind", MEMBER)
    mine = await _open("northwind", ADMIN)
    member = await _user_id(MEMBER)
    client = await _as(app, ADMIN)

    async def found(**params: str) -> set[str]:
        answer = await client.get("/api/v1/audit", params={"limit": 200, **params})
        assert answer.status_code == 200, answer.text
        return {e["target_id"] for e in answer.json()["items"] if e["action"] == "conversation.create"}

    for words in (MEMBER, MEMBER.split("@", maxsplit=1)[0]):
        assert theirs not in await found(q=words), "a match on the person would name them"
    assert mine in await found(q=ADMIN), "their own gestures answer to their own name"
    assert theirs in await found(q=theirs), "the gesture itself is still found by what it is about"

    for kind in ("ndjson", "csv"):
        file = await client.get(
            "/api/v1/audit/export", params={"format": kind, "action": "conversation.create"}
        )
        assert file.status_code == 200, file.text
        assert theirs in file.text and mine in file.text and ADMIN in file.text
        assert member not in file.text and MEMBER not in file.text
        by_person = await client.get("/api/v1/audit/export", params={"format": kind, "actor": MEMBER})
        assert theirs not in by_person.text
        about = await client.get("/api/v1/audit/export", params={"format": kind, "person": member})
        assert about.status_code == 200 and theirs not in about.text
        assert "member." in about.text, "what was done to them is still there"


async def test_the_mcp_door_masks_like_the_console(
    client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    from tranibor_api.schemas import AuditEntry
    from tranibor_api.services.audit_personal import is_personal, masked

    row = AuditEntry(
        id="1",
        actor_id="someone",
        actor_kind="user",
        action="conversation.file.erase",
        payload={"filename": SECRET, "conversation": "c"},
        ts=utcnow(),
    )
    seen = masked(row, "somebody else")
    assert seen.actor_withheld and seen.actor_id is None and seen.payload == {"conversation": "c"}
    assert masked(row, "someone") == row
    assert is_personal("artifact.erase", {"why": "conversation deleted"})
    assert not is_personal("artifact.erase", {"why": "asked"})
    assert not is_personal("org.connector.create")


@pytest.mark.usefixtures("synthetic_installation")
async def test_a_person_s_memory_gestures_leave_the_space_and_never_the_text(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    await _agent(client)
    await _assistant(client)
    from tranibor_api.db.models import AssistantInstallation
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        installation = (await session.execute(select(AssistantInstallation))).scalar_one()
    base = f"/api/v1/me/assistants/northwind/{installation.slug}"
    space = f"{base}/memory/instrument_notes/US0378331005"
    body = {"action": "add", "content": SECRET}
    added = await client.patch(space, json=body)
    assert added.status_code == 200, added.text
    assert (await client.get(f"{base}/memory-export")).status_code == 200
    assert (await client.delete(space)).status_code == 204

    rows = await _rows("assistant.memory.edit", "assistant.memory.export", "assistant.memory.erase")
    assert [r.action for r in rows] == [
        "assistant.memory.edit",
        "assistant.memory.export",
        "assistant.memory.erase",
    ]
    assert {r.target_id for r in rows} == {installation.id}
    assert rows[0].payload == {"space": "instrument_notes", "change": "add"}
    assert rows[2].payload == {"space": "instrument_notes", "everything": True}
    text = str([r.payload for r in rows])
    assert SECRET not in text and "US0378331005" not in text, "neither the memory nor its subject"


async def _spent(email: str, conversation: str | None = None, cost: float = 1.0) -> None:
    """One turn booked for the person, as `_book_turn` books it."""
    from tranibor_api.db.models import CostLedger, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
        session.add(
            CostLedger(
                org_id=org,
                user_id=user,
                session_id=conversation,
                kind="model",
                cost_usd=cost,
                ts=utcnow() - timedelta(seconds=1),
            )
        )


async def test_team_totals_withhold_a_cell_of_fewer_than_five_and_name_nobody(
    app: Any, client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    await _agent(client)
    people = [f"p{i}@northwind.dev" for i in range(7)]
    for email in people:
        await add_member(client, email, "contributor")
        await (await _as(app, email)).aclose()
    client = await _as(app, ADMIN)
    for slug, members in (("large", people[:5]), ("small", people[5:])):
        created = await client.post(f"{ORG}/groups", json={"slug": slug, "name": slug})
        assert created.status_code == 201, created.text
        for email in members:
            added = await client.post(f"{ORG}/groups/{slug}/members", json={"email": email})
            assert added.status_code in (200, 201), added.text
    for email in people:
        await _spent(email)
    await _spent(people[0])

    answer = await client.get(f"{ORG}/assistant-usage", params={"by": "group"})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    cells = {c["key"]: c for c in body["rows"]}
    assert (cells["large"]["people"], cells["large"]["turns"], cells["large"]["cost_usd"]) == (5, 6, 6.0)
    assert cells["small"] == {
        "month": cells["large"]["month"],
        "key": "small",
        "withheld": True,
        "conversations": None,
        "turns": None,
        "people": None,
        "cost_usd": None,
    }
    assert body["totals"][0]["withheld"] is True, "the total minus the large group would give the small one"
    assert not any(email in answer.text for email in people)

    by_project = (await client.get(f"{ORG}/assistant-usage", params={"by": "project"})).json()
    assert [(c["key"], c["people"]) for c in by_project["rows"]] == [("—", 7)]
    assert by_project["totals"][0]["turns"] == 8

    plain = await _as(app, people[0])
    assert (await plain.get(f"{ORG}/assistant-usage")).status_code == 403
