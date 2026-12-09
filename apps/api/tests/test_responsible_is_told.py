"""An agent's responsible person is told what happens to it (ADR 0252 §1, S90-13).

In their inbox: when they become responsible (and only they, of the agent's watchers), when the agent is
suspended (a stop, a monthly budget) and when its eval gate refuses a publication. The refusal answers 409
and rolls the request back; the notice is kept all the same.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import ADMIN, ORG, SPEC, add_member, as_user, create_agent

ADMIN2 = "admin2@northwind.dev"
WATCHER = "watcher@northwind.dev"
VIP = {"name": "vip", "input": {"title": "VIP outage"}, "must_contain": ["Escalate VIP outage"]}


async def _inbox(client: AsyncClient, email: str) -> list[dict[str, Any]]:
    await as_user(client, email)
    listed = await client.get(f"{ORG}/agent-notifications")
    assert listed.status_code == 200, listed.text
    return list(listed.json()["items"])


def _kinds(items: list[dict[str, Any]]) -> list[tuple[str, str | None]]:
    return [(i["kind"], i.get("detail")) for i in items]


async def test_the_person_who_becomes_responsible_is_told_and_only_them(
    client: AsyncClient, org: str
) -> None:
    await add_member(client, ADMIN2, "org_admin")
    await add_member(client, WATCHER, "org_admin")
    await as_user(client, ADMIN)
    assert (await create_agent(client, "triage")).status_code == 201
    await as_user(client, WATCHER)
    assert (await client.put(f"{ORG}/agents/triage/watch", json={"level": "all"})).status_code in {200, 204}

    await as_user(client, ADMIN)
    moved = await client.post(f"{ORG}/agents/triage/owner", json={"email": ADMIN2})
    assert moved.status_code == 200, moved.text

    assert ("now_responsible", "transfer") in _kinds(await _inbox(client, ADMIN2))
    assert all(kind != "now_responsible" for kind, _ in _kinds(await _inbox(client, WATCHER)))


async def test_a_member_removal_tells_the_successor(client: AsyncClient, org: str) -> None:
    await add_member(client, ADMIN2, "org_admin")
    await as_user(client, ADMIN2)
    assert (await create_agent(client, "triage")).status_code == 201
    await as_user(client, ADMIN)
    members = (await client.get(f"{ORG}/members", params={"limit": 200})).json()["items"]
    admin2_id = next(m["user_id"] for m in members if m["email"] == ADMIN2)
    # Someone else removes ADMIN2, so the successor (ADMIN) is not the actor of the removal.
    await add_member(client, WATCHER, "org_admin")
    await as_user(client, WATCHER)
    assert (await client.delete(f"{ORG}/members/{admin2_id}")).status_code == 204

    assert ("now_responsible", "member_removed") in _kinds(await _inbox(client, ADMIN))


async def test_a_stop_tells_the_responsible_person(client: AsyncClient, org: str) -> None:
    await add_member(client, ADMIN2, "org_admin")
    await as_user(client, ADMIN2)
    assert (await create_agent(client, "triage")).status_code == 201

    await as_user(client, ADMIN)
    stopped = await client.post(f"{ORG}/agents/triage/stop", json={"reason": "it deletes branches"})
    assert stopped.status_code == 200, stopped.text

    assert ("suspended", "stopped") in _kinds(await _inbox(client, ADMIN2))
    assert all(kind != "suspended" for kind, _ in _kinds(await _inbox(client, ADMIN))), "not the stopper"


async def test_a_budget_suspension_tells_the_responsible_person(client: AsyncClient, org: str) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.budget_alerts import suspend_for_budget

    await add_member(client, ADMIN2, "org_admin")
    await as_user(client, ADMIN2)
    assert (await create_agent(client, "triage")).status_code == 201
    async with session_scope(orgs="*") as session:
        from sqlalchemy import select

        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        assert await suspend_for_budget(session, org_id, "triage", spent=12.5, cap=10.0)

    assert ("suspended", "budget") in _kinds(await _inbox(client, ADMIN2))


async def test_a_publication_refused_by_the_eval_gate_is_told_although_the_request_rolls_back(
    client: AsyncClient, org: str
) -> None:
    await add_member(client, ADMIN2, "org_admin")
    await as_user(client, ADMIN2)
    passing = {**SPEC, "instructions": "Escalate {{ ticket.title }}.", "evals": [VIP]}
    created = await client.post(
        f"{ORG}/agents", json={"slug": "triage", "display_name": "T", "spec": passing}
    )
    assert created.status_code == 201, created.text

    await as_user(client, ADMIN)
    failing = {**SPEC, "instructions": "Sort the ticket.", "evals": [VIP]}
    refused = await client.post(
        f"{ORG}/agents/triage/versions/publish", json={"spec": failing, "message": "x", "base_version": 1}
    )
    assert refused.status_code == 409 and refused.json()["code"] == "eval_failed", refused.text

    told = [i for i in await _inbox(client, ADMIN2) if i["kind"] == "eval_refused"]
    assert told and told[0]["detail"] == "publication" and told[0]["version"] == 2, told
    assert (await client.get(f"{ORG}/agents/triage/versions/2")).status_code == 404, "v2 was not published"
