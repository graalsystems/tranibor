# SPDX-License-Identifier: Apache-2.0
"""`member`: belongs to the organisation and to no team project (ADR 0372).

They have their space and their discussions; no team project, until a role on one opens it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from tranibor_contracts import Role

from .conftest import login

ORG = "/api/v1/orgs/northwind"
MEMBER = "newcomer@northwind.dev"


def test_the_member_role_opens_no_project_and_ranks_as_none() -> None:
    from tranibor_api.rbac import Permission, Principal, rank_of

    principal = Principal(user_id="u", email="u@n.dev", org_roles={"northwind": Role.MEMBER})
    for slug in (None, "billing-api"):
        assert not principal.can(Permission.PROJECT_READ, "northwind", slug)
        assert not principal.can(Permission.ITEM_CONTROL, "northwind", slug)
    assert principal.role_for("northwind") is Role.MEMBER
    # No role on a team project: what asks "do they belong to it?" (an agent's pins, a code session, the
    # person responsible for an item) answers no.
    assert principal.role_for("northwind", "billing-api") is None
    assert rank_of(Role.MEMBER) < rank_of(Role.VIEWER)


@pytest.fixture
async def newcomer(app: Any, admin: str, client: AsyncClient) -> AsyncIterator[AsyncClient]:
    await login(client, "admin@northwind.dev")
    added = await client.post(f"{ORG}/members", json={"email": MEMBER, "role": "member"})
    assert added.status_code in (200, 201), added.text
    one = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
    try:
        await login(one, MEMBER)
        yield one
    finally:
        await one.aclose()


async def test_a_member_has_their_space_and_no_team_project(
    newcomer: AsyncClient, project: dict[str, Any], client: AsyncClient
) -> None:
    listed = await newcomer.get(f"{ORG}/projects")
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"] == []
    assert (await newcomer.get(f"/api/v1/projects/{project['id']}")).status_code == 404
    space = await newcomer.get(f"{ORG}/me/space")
    assert space.status_code == 200, space.text
    # Ask: the same answer as any member's (a discussion, or "no assistant" where none is installed).
    talk = await newcomer.post("/api/v1/me/conversations", json={"org": "northwind"})
    assert talk.status_code in (200, 201, 409), talk.text


async def test_a_role_on_a_project_opens_that_project(
    newcomer: AsyncClient, project: dict[str, Any], client: AsyncClient
) -> None:
    await login(client, "admin@northwind.dev")
    slug = project["slug"]
    body = {"email": MEMBER, "role": "contributor", "project_slug": slug}
    assert (await client.post(f"{ORG}/members", json=body)).status_code in (200, 201)
    assert [p["slug"] for p in (await newcomer.get(f"{ORG}/projects")).json()["items"]] == [slug]


async def test_member_is_not_a_role_of_a_project(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    slug = project["slug"]
    body = {"email": MEMBER, "role": "member", "project_slug": slug}
    assert (await client.post(f"{ORG}/members", json=body)).status_code == 422
