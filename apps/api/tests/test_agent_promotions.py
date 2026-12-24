"""A personal agent is its owner's: an administrator reads it for audit and leaves a trace, and its owner asks
for its promotion (S105-17, ADR 0348 §13).

An administrator sees someone's personal agent, halts it and reads it, and every such read is in the audit log
(`agent.read`: who, which agent, what, the version and the file); they never publish, fork or move it. Its
owner asks for a promotion: whoever decides it (an org_admin, or the project's project_owner, who reads it
while it is pending) accepts (the agent moves) or refuses. Every test here fails when the trace, the request
or its decision is loosened.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import ADMIN, ORG, SPEC, add_member, as_user, create_agent, make_project

DEV = "dev@northwind.dev"
OTHER = "other@northwind.dev"
LEAD = "lead@northwind.dev"


async def _foreign_reads() -> list[tuple[str | None, str, Any, Any]]:
    """The `agent.read` entries: (actor's email, what, version, path), oldest first."""
    from tranibor_api.db.models import AuditLog, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(User.email, AuditLog.payload)
                .outerjoin(User, User.id == AuditLog.actor_id)
                .where(AuditLog.action == "agent.read")
                .order_by(AuditLog.ts, AuditLog.id)
            )
        ).all()
    return [(email, p["read"], p["version"], p["path"]) for email, p in rows]


async def _personal(client: AsyncClient, slug: str = "helper") -> None:
    await add_member(client, DEV, "contributor")
    await add_member(client, OTHER, "contributor")
    await as_user(client, DEV)
    created = await create_agent(client, slug, scope="personal", description="What I keep to myself")
    assert created.status_code == 201, created.text


async def _ask(client: AsyncClient, slug: str = "helper", **body: Any) -> dict[str, Any]:
    await as_user(client, DEV)
    asked = await client.post(f"{ORG}/agents/{slug}/promotion-requests", json={"scope": "org", **body})
    assert asked.status_code == 201, asked.text
    return dict(asked.json())


async def _reads(client: AsyncClient, who: str, slug: str = "helper") -> int:
    """The status of `who` reading version 1."""
    await as_user(client, who)
    return (await client.get(f"{ORG}/agents/{slug}/versions/1")).status_code


async def test_the_owner_s_reads_leave_no_trace(client: AsyncClient, org: str) -> None:
    await _personal(client)
    await as_user(client, DEV)
    assert (await client.get(f"{ORG}/agents/helper")).json()["description"] == "What I keep to myself"
    assert await _reads(client, DEV) == 200
    assert await _foreign_reads() == []


async def test_an_administrator_reads_a_personal_agent_and_every_read_is_audited(
    client: AsyncClient, org: str
) -> None:
    await _personal(client)
    await as_user(client, ADMIN)
    listed = {a["slug"]: a for a in (await client.get(f"{ORG}/agents")).json()["items"]}
    assert listed["helper"]["description"] is None, "a list never carries someone else's personal agent"
    assert await _foreign_reads() == []

    shown = (await client.get(f"{ORG}/agents/helper")).json()
    assert shown["owner"] == DEV and shown["description"] == "What I keep to myself"
    assert shown["can"]["read"] is True and shown["can"]["halt"] is True and shown["can"]["publish"] is False
    assert await _reads(client, ADMIN) == 200
    assert (await client.get(f"{ORG}/agents/helper/export")).status_code == 200
    assert await _foreign_reads() == [
        (ADMIN, "definition", 1, None),
        (ADMIN, "version", 1, None),
        (ADMIN, "export", None, None),
    ]


async def test_an_administrator_halts_a_personal_agent_but_never_acts_as_its_owner(
    client: AsyncClient, org: str
) -> None:
    await _personal(client)
    await as_user(client, ADMIN)
    assert (await client.patch(f"{ORG}/agents/helper", json={"description": "mine now"})).status_code == 403
    assert (await client.post(f"{ORG}/agents/helper/versions", json=SPEC)).status_code == 403
    fork = await client.post(f"{ORG}/agents/helper/fork", json={"slug": "copied", "scope": "org"})
    assert fork.status_code == 403
    moved = await client.post(f"{ORG}/agents/helper/scope", json={"scope": "org"})
    assert moved.status_code == 403 and "owner asks" in moved.text

    suspended = await client.patch(f"{ORG}/agents/helper", json={"status": "suspended"})
    assert suspended.status_code == 200 and suspended.json()["status"] == "suspended"
    assert suspended.json()["description"] is None and await _foreign_reads() == []


async def test_the_owner_asks_the_administrator_reads_and_accepts(client: AsyncClient, org: str) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _personal(client)
    asked = await _ask(client, message="Useful to the whole team")
    assert asked["status"] == "pending" and asked["version"] == 1 and asked["owner"] == DEV
    assert await _reads(client, OTHER) == 404

    await as_user(client, ADMIN)
    waiting = (await client.get(f"{ORG}/agent-promotion-requests", params={"status": "pending"})).json()
    assert [(r["agent"], r["message"]) for r in waiting["items"]] == [("helper", "Useful to the whole team")]
    shown = (await client.get(f"{ORG}/agents/helper")).json()
    assert shown["can"]["decide_promotion"] is True

    accepted = await client.post(f"{ORG}/agent-promotion-requests/{asked['id']}/accept")
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["scope"] == "org"
    assert await _reads(client, OTHER) == 200
    async with session_scope(orgs="*") as session:
        moved = (await session.execute(select(AuditLog).where(AuditLog.action == "agent.scope"))).scalar_one()
        assert moved.payload["request"] == asked["id"] and moved.payload["after"] == "org"
    await as_user(client, DEV)
    mine = (await client.get(f"{ORG}/agent-promotion-requests")).json()["items"]
    assert [(r["status"], r["decided_by"]) for r in mine] == [("accepted", ADMIN)]


async def test_a_refusal_says_why_and_ends_the_project_owner_s_read(client: AsyncClient, org: str) -> None:
    await make_project(client, "dev")
    await _personal(client)
    await add_member(client, LEAD, "project_owner", project="dev")
    asked = await _ask(client, scope="project", project="dev")
    assert await _reads(client, LEAD) == 200
    await as_user(client, LEAD)
    refused = await client.post(
        f"{ORG}/agent-promotion-requests/{asked['id']}/refuse", json={"reason": "It reads too widely"}
    )
    assert refused.status_code == 200 and refused.json()["status"] == "refused"
    assert await _reads(client, LEAD) == 404
    assert [(who, what) for who, what, *_ in await _foreign_reads()] == [(LEAD, "version")]
    await as_user(client, ADMIN)
    again = await client.post(f"{ORG}/agent-promotion-requests/{asked['id']}/accept")
    assert again.status_code == 409
    await as_user(client, DEV)
    mine = (await client.get(f"{ORG}/agent-promotion-requests")).json()["items"]
    assert [(r["status"], r["reason"]) for r in mine] == [("refused", "It reads too widely")]


async def test_accepting_is_refused_once_the_agent_changed(client: AsyncClient, org: str) -> None:
    await _personal(client)
    asked = await _ask(client)
    await as_user(client, DEV)
    assert (await client.post(f"{ORG}/agents/helper/versions", json=SPEC)).status_code == 201
    await as_user(client, ADMIN)
    stale = await client.post(f"{ORG}/agent-promotion-requests/{asked['id']}/accept")
    assert stale.status_code == 409 and "v1" in stale.text and "v2" in stale.text
    assert (await client.get(f"{ORG}/agents/helper")).json()["scope"] == "personal"


async def test_a_project_owner_decides_a_promotion_to_their_project(client: AsyncClient, org: str) -> None:
    await make_project(client, "dev")
    await make_project(client, "ops")
    await _personal(client)
    await add_member(client, LEAD, "project_owner", project="dev")
    await add_member(client, "ops-lead@northwind.dev", "project_owner", project="ops")
    assert await _reads(client, LEAD) == 404
    asked = await _ask(client, scope="project", project="dev")
    assert await _reads(client, "ops-lead@northwind.dev") == 404
    await as_user(client, "ops-lead@northwind.dev")
    assert (await client.get(f"{ORG}/agent-promotion-requests")).json()["items"] == []
    refused = await client.post(f"{ORG}/agent-promotion-requests/{asked['id']}/accept")
    assert refused.status_code == 403 and "dev" in refused.text
    assert await _reads(client, LEAD) == 200
    await as_user(client, LEAD)
    assert [r["agent"] for r in (await client.get(f"{ORG}/agent-promotion-requests")).json()["items"]] == [
        "helper"
    ]
    accepted = await client.post(f"{ORG}/agent-promotion-requests/{asked['id']}/accept")
    assert accepted.status_code == 200, accepted.text
    assert (accepted.json()["scope"], accepted.json()["project"]) == ("project", "dev")


async def test_only_the_owner_withdraws_and_the_read_ends(client: AsyncClient, org: str) -> None:
    await make_project(client, "dev")
    await _personal(client)
    await add_member(client, LEAD, "project_owner", project="dev")
    asked = await _ask(client, scope="project", project="dev")
    await as_user(client, OTHER)
    assert (await client.post(f"{ORG}/agent-promotion-requests/{asked['id']}/withdraw")).status_code == 404
    await as_user(client, DEV)
    second = await client.post(f"{ORG}/agents/helper/promotion-requests", json={"scope": "org"})
    assert second.status_code == 409
    withdrawn = await client.post(f"{ORG}/agent-promotion-requests/{asked['id']}/withdraw")
    assert withdrawn.status_code == 200 and withdrawn.json()["status"] == "withdrawn"
    assert await _reads(client, LEAD) == 404


async def test_only_the_owner_asks(client: AsyncClient, org: str) -> None:
    await _personal(client)
    for who in (ADMIN, OTHER):
        await as_user(client, who)
        refused = await client.post(f"{ORG}/agents/helper/promotion-requests", json={"scope": "org"})
        assert refused.status_code in {403, 404}, who


async def test_an_agent_whose_owner_left_is_read_by_an_administrator_alone(
    client: AsyncClient, org: str
) -> None:
    await _personal(client)
    asked = await _ask(client)
    await as_user(client, ADMIN)
    members = (await client.get(f"{ORG}/members", params={"limit": 200})).json()["items"]
    dev_id = next(m["user_id"] for m in members if m["email"] == DEV)
    assert (await client.delete(f"{ORG}/members/{dev_id}")).status_code == 204
    assert await _reads(client, ADMIN) == 200
    assert await _foreign_reads() == [(ADMIN, "version", 1, None)]
    await as_user(client, ADMIN)
    assert (await client.get(f"{ORG}/agent-promotion-requests", params={"status": "pending"})).json()[
        "items"
    ] == []
    withdrawn = await client.post(f"{ORG}/agent-promotion-requests/{asked['id']}/accept")
    assert withdrawn.status_code == 409
