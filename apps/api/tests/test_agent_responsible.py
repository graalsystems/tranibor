"""Every agent has a responsible person, kept true when people leave (ADR 0252, S90-13).

The owner is the agent's responsible person. A transfer names someone who can manage the agent, and a
member's removal hands over, in the same transaction, every agent they answered for and can no longer
manage: a project agent to the project's oldest `project_owner`, else the oldest `org_admin`; an
organisation agent to the oldest `org_admin`; a personal agent loses its owner. The responsible person
watches the agent at level `all` and cannot stop while responsible.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user, create_agent, make_project

OWNER = "owner@northwind.dev"
SECOND = "second@northwind.dev"
DEV = "dev@northwind.dev"
ADMIN2 = "admin2@northwind.dev"


async def _owner(client: AsyncClient, slug: str) -> Any:
    await as_user(client, ADMIN)
    agent = await client.get(f"{ORG}/agents/{slug}")
    assert agent.status_code == 200, agent.text
    return agent.json()["owner"]


async def _user_id(client: AsyncClient, email: str) -> str:
    await as_user(client, ADMIN)
    members = (await client.get(f"{ORG}/members", params={"limit": 200})).json()["items"]
    return next(m["user_id"] for m in members if m["email"] == email)


async def _transfers(client: AsyncClient) -> list[dict[str, Any]]:
    await as_user(client, ADMIN)
    events = (await client.get("/api/v1/audit", params={"target_type": "agent"})).json()["items"]
    return [e for e in events if e["action"] == "agent.transfer"]


async def test_a_transfer_names_someone_who_can_manage_the_agent(client: AsyncClient, org: str) -> None:
    await make_project(client, "shop")
    await add_member(client, OWNER, "project_owner", project="shop")
    await add_member(client, DEV, "contributor", project="shop")
    await as_user(client, OWNER)
    assert (await create_agent(client, "shop-helper", scope="project", project="shop")).status_code == 201

    refused = await client.post(f"{ORG}/agents/shop-helper/owner", json={"email": DEV})
    assert refused.status_code == 422, refused.text
    assert "project_owner" in refused.text and "responsible" in refused.text

    await add_member(client, SECOND, "project_owner", project="shop")
    await as_user(client, OWNER)
    moved = await client.post(f"{ORG}/agents/shop-helper/owner", json={"email": SECOND})
    assert moved.status_code == 200, moved.text


async def test_removing_a_project_owner_hands_their_project_agent_to_the_next_owner(
    client: AsyncClient, org: str
) -> None:
    await make_project(client, "shop")
    await add_member(client, OWNER, "project_owner", project="shop")
    await add_member(client, SECOND, "project_owner", project="shop")
    await as_user(client, OWNER)
    assert (await create_agent(client, "shop-helper", scope="project", project="shop")).status_code == 201
    owner_id = await _user_id(client, OWNER)
    # The administrator who created the project is its oldest project_owner: leave SECOND as the only other.
    admin_id = await _user_id(client, ADMIN)
    assert (await client.delete(f"{ORG}/members/{admin_id}", params={"project": "shop"})).status_code == 204

    removed = await client.delete(f"{ORG}/members/{owner_id}", params={"project": "shop"})

    assert removed.status_code == 204, removed.text
    assert await _owner(client, "shop-helper") == SECOND
    transfer = (await _transfers(client))[0]
    assert transfer["payload"]["reason"] == "member_removed"
    assert (transfer["payload"]["before"], transfer["payload"]["after"]) == (OWNER, SECOND)


async def test_with_no_other_project_owner_the_project_agent_goes_to_an_administrator(
    client: AsyncClient, org: str
) -> None:
    await make_project(client, "shop")
    await add_member(client, OWNER, "project_owner", project="shop")
    await as_user(client, OWNER)
    assert (await create_agent(client, "shop-helper", scope="project", project="shop")).status_code == 201
    owner_id = await _user_id(client, OWNER)
    admin_id = await _user_id(client, ADMIN)
    assert (await client.delete(f"{ORG}/members/{admin_id}", params={"project": "shop"})).status_code == 204

    assert (await client.delete(f"{ORG}/members/{owner_id}", params={"project": "shop"})).status_code == 204

    assert await _owner(client, "shop-helper") == ADMIN, "no project_owner left: an org_admin takes it"


async def test_removing_an_administrator_hands_their_organisation_agent_to_another(
    client: AsyncClient, org: str
) -> None:
    await add_member(client, ADMIN2, "org_admin")
    await as_user(client, ADMIN2)
    assert (await create_agent(client, "triage")).status_code == 201
    admin2_id = await _user_id(client, ADMIN2)

    assert (await client.delete(f"{ORG}/members/{admin2_id}")).status_code == 204

    assert await _owner(client, "triage") == ADMIN
    # The new responsible person watches it.
    agent = (await client.get(f"{ORG}/agents/triage")).json()
    assert agent["social"]["watching"] == "all"


async def test_a_departing_members_personal_agent_is_orphaned(client: AsyncClient, org: str) -> None:
    await add_member(client, DEV, "contributor")
    await as_user(client, DEV)
    assert (await create_agent(client, "mine", scope="personal")).status_code == 201
    dev_id = await _user_id(client, DEV)

    assert (await client.delete(f"{ORG}/members/{dev_id}")).status_code == 204

    assert await _owner(client, "mine") is None
    transfer = (await _transfers(client))[0]
    assert transfer["payload"]["orphaned"] is True


async def test_a_member_who_can_still_manage_keeps_their_agents(client: AsyncClient, org: str) -> None:
    """Removing a project membership from an administrator changes nothing: they still manage it."""
    await make_project(client, "shop")
    await add_member(client, ADMIN2, "org_admin")
    await add_member(client, ADMIN2, "project_owner", project="shop")
    await as_user(client, ADMIN2)
    assert (await create_agent(client, "shop-helper", scope="project", project="shop")).status_code == 201
    admin2_id = await _user_id(client, ADMIN2)

    assert (await client.delete(f"{ORG}/members/{admin2_id}", params={"project": "shop"})).status_code == 204

    assert await _owner(client, "shop-helper") == ADMIN2
    assert await _transfers(client) == []


async def test_a_role_change_that_removes_the_right_hands_the_agents_over(
    client: AsyncClient, org: str
) -> None:
    await add_member(client, ADMIN2, "org_admin")
    await as_user(client, ADMIN2)
    assert (await create_agent(client, "triage")).status_code == 201

    await add_member(client, ADMIN2, "contributor")  # the same membership, a lesser role

    assert await _owner(client, "triage") == ADMIN
    transfer = (await _transfers(client))[0]
    assert transfer["payload"]["reason"] == "role_changed"
