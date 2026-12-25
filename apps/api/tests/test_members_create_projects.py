"""An organisation lets its members create projects, and an owner archives theirs (ADR 0382, S100-11)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from .agent_scopes_kit import add_member
from .conftest import login
from .kits.mcp_admin_kit import audit_rows, mint_token, rpc

ORG = "/api/v1/orgs/northwind"
LEA = "lea@northwind.dev"


@pytest.fixture
async def lea(app: Any, client: AsyncClient, project: dict[str, Any]) -> AsyncIterator[AsyncClient]:
    """A person of the organisation who only reads it, and administers nothing."""
    await add_member(client, LEA, "viewer")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as person:
        await login(person, LEA)
        yield person


async def _open(client: AsyncClient, choice: str | None = "members") -> None:
    answer = await client.patch(ORG, json={"project_creation": choice})
    assert answer.status_code == 200, answer.text
    assert answer.json()["project_creation"] == (choice or "admins")


async def _create(person: AsyncClient, slug: str) -> Any:
    return await person.post(f"{ORG}/projects", json={"slug": slug, "name": slug, "config": _config(slug)})


def _config(slug: str) -> dict[str, Any]:
    return {"slug": slug, "org": "northwind"}


async def test_only_administrators_create_until_one_of_them_says_otherwise(
    client: AsyncClient, lea: AsyncClient
) -> None:
    (seen,) = (await lea.get("/api/v1/orgs")).json()["items"]
    assert seen["project_creation"] == "admins"
    refused = await _create(lea, "content")
    assert refused.status_code == 403 and "in its settings" in refused.json()["detail"]
    own_choice = await lea.patch(ORG, json={"project_creation": "members"})
    assert own_choice.status_code == 403, "a member does not open it to themselves"

    await _open(client)
    (seen,) = (await lea.get("/api/v1/orgs")).json()["items"]
    assert seen["project_creation"] == "members", "the console offers the button from this answer"
    created = await _create(lea, "content")
    assert created.status_code == 201, created.text
    (opened,) = await audit_rows("org.update")
    assert [opened.payload[side]["project_creation"] for side in ("before", "after")] == ["admins", "members"]
    await _open(client, None)
    assert (await _create(lea, "another")).status_code == 403, "closed again, from the next request"


async def test_who_creates_a_project_owns_that_one_and_no_other(
    client: AsyncClient, lea: AsyncClient, project: dict[str, Any]
) -> None:
    await _open(client)
    mine = (await _create(lea, "content")).json()["id"]
    renamed = await lea.patch(f"/api/v1/projects/{mine}", json={"name": "Content"})
    assert renamed.status_code == 200, renamed.text
    theirs = f"/api/v1/projects/{project['id']}"
    assert (await lea.patch(theirs, json={"name": "Mine"})).status_code == 403
    assert (await lea.delete(theirs)).status_code == 403

    assert (await lea.delete(f"/api/v1/projects/{mine}")).status_code == 204
    assert (await lea.get(f"/api/v1/projects/{mine}")).json()["status"] == "archived"
    erased = await lea.post(f"/api/v1/projects/{mine}/erase", json={"confirm": "content"})
    assert erased.status_code == 403, "erasing stays the administrator's"


def test_only_a_person_with_a_role_in_the_organisation_creates() -> None:
    from tranibor_api.rbac import Permission, Principal
    from tranibor_contracts import Role

    def creates(project_slug: str | None = None, **who: Any) -> bool:
        principal = Principal(user_id="u", email=LEA, creates_projects_in=frozenset({"northwind"}), **who)
        return principal.can(Permission.PROJECT_CREATE, "northwind", project_slug)

    member = {"org_roles": {"northwind": Role.VIEWER}}
    assert creates(**member) and not creates("billing-api", **member)
    assert not creates(project_roles={"northwind/billing-api": Role.PROJECT_OWNER}), "a guest of one project"
    assert not creates(kind="machine", **member) and not creates(kind="outpost", **member)
    assert not creates(org_roles={"elsewhere": Role.VIEWER})


async def test_a_member_creates_then_archives_a_project_through_the_door(
    app: Any, client: AsyncClient, lea: AsyncClient
) -> None:
    async def names(token: str) -> set[str]:
        return {t["name"] for t in (await rpc(app, token, "tools/list"))["result"]["tools"]}

    async def call(token: str, tool: str, **arguments: Any) -> dict[str, Any]:
        return dict((await rpc(app, token, "tools/call", {"name": tool, "arguments": arguments}))["result"])

    token = await mint_token(app, LEA, "mcp:write")
    assert "create_project" not in await names(token)
    await _open(client)
    assert "create_project" in await names(token)
    created = await call(token, "create_project", name="Content publishing")
    assert not created.get("isError"), created["content"][0]["text"]

    target = {"project": "northwind:content-publishing"}
    unsure = await call(token, "archive_project", **target, confirm="yes")
    assert unsure["isError"] and "content-publishing" in unsure["content"][0]["text"]
    done = await call(token, "archive_project", **target, confirm="content-publishing")
    assert not done.get("isError") and done["structuredContent"]["status"] == "archived"
    (row,) = await audit_rows("project.archive")
    assert row.actor_id is not None and "mcp" in str(row.payload), "the archive says who and by which door"


async def test_a_discussion_bound_to_a_project_does_not_create_another(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AgentSessionRecord, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Permission, Principal
    from tranibor_api.services.conversation_origin import narrowed
    from tranibor_contracts import Role

    person = Principal(
        user_id="u",
        email=LEA,
        org_roles={"northwind": Role.VIEWER},
        creates_projects_in=frozenset({"northwind"}),
    )
    assert person.can(Permission.PROJECT_CREATE, "northwind")
    async with session_scope() as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        record = AgentSessionRecord(org_id=org_id, origin={"project_id": project["id"]})
        bound = await narrowed(session, person, record)
    assert bound is not None and bound.can(Permission.PROJECT_READ, "northwind", "billing-api")
    assert not bound.can(Permission.PROJECT_CREATE, "northwind")
