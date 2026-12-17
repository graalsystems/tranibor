"""The MCP door sets up a project (ADR 0311): it creates one and describes how it is set up.

Each write calls the REST route's own function as the person: the rights, the refusals and the audit rows are
the route's, the rows carry `canal: mcp`, and a refusal leaves nothing. A tool the person may not use is not
announced, and calling it answers -32602 like an unknown tool.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import ADMIN, add_member, as_user
from .kits.mcp_admin_kit import audit_rows, rpc
from .kits.mcp_admin_kit import mint_token as token_of

MEMBER = "lea@northwind.dev"
SETUP_WRITES = {"create_project"}


async def _names(app: Any, token: str, path: str = "/mcp") -> set[str]:
    if path == "/mcp":
        listed = await rpc(app, token, "tools/list")
    else:
        from httpx import ASGITransport

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as door:
            response = await door.post(
                path,
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                headers={"Authorization": f"Bearer {token}"},
            )
            listed = response.json()
    return {tool["name"] for tool in listed["result"]["tools"]}


async def _call(app: Any, token: str, tool: str, /, **arguments: Any) -> Any:
    return await rpc(app, token, "tools/call", {"name": tool, "arguments": arguments})


# -- who sees the tools --------------------------------------------------------------------------------


async def test_create_project_is_announced_to_an_administrator_with_a_write_token(
    app: Any, client: AsyncClient, admin: str
) -> None:
    assert "create_project" in await _names(app, await token_of(app, ADMIN, "mcp:write"))
    assert "create_project" not in await _names(app, await token_of(app, ADMIN, "mcp:read")), (
        "a write needs mcp:write"
    )
    assert "describe_project" in await _names(app, await token_of(app, ADMIN, "mcp:read"))


async def test_a_member_who_may_not_create_a_project_does_not_see_the_tool(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    await add_member(client, MEMBER, "project_owner", project="billing-api")
    token = await token_of(app, MEMBER, "mcp:write")
    assert "create_project" not in await _names(app, token), "project:create is the organisation's"
    called = await _call(app, token, "create_project", name="Elsewhere")
    assert called["error"]["code"] == -32602, "a tool outside the rights answers like an unknown tool"


async def test_a_projects_door_does_not_offer_to_create_a_project(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    token = await token_of(app, ADMIN, "mcp:write")
    names = await _names(app, token, "/mcp/projects/northwind:billing-api")
    assert "create_project" not in names and "describe_project" in names


# -- create_project ------------------------------------------------------------------------------------


async def test_create_project_creates_a_draft_the_person_owns_through_the_route(
    app: Any, client: AsyncClient, admin: str
) -> None:
    token = await token_of(app, ADMIN, "mcp:write")
    result = (
        await _call(
            app,
            token,
            "create_project",
            name="Tranibor Agents",
            repositories=["https://github.com/northwind/agents", "https://github.com/northwind/docs"],
        )
    )["result"]
    assert result["isError"] is False, result
    made = result["structuredContent"]
    assert made["project"] == "northwind:tranibor-agents", "the slug comes from the name"
    assert made["tracker"] == "internal"
    assert [(r["url"], r["primary"]) for r in made["repositories"]] == [
        ("https://github.com/northwind/agents", True),
        ("https://github.com/northwind/docs", False),
    ]
    assert made["console_url"].endswith("/p/tranibor-agents")

    await as_user(client, ADMIN)
    read = await client.get("/api/v1/projects/northwind:tranibor-agents")
    assert read.status_code == 200, read.text
    assert read.json()["status"] == "draft"
    members = (await client.get("/api/v1/orgs/northwind/members")).json()["items"]
    assert any(
        m["email"] == ADMIN and m.get("project_slug") == "tranibor-agents" and m["role"] == "project_owner"
        for m in members
    ), "its creator owns it, as through the REST route"
    created = [row for row in await audit_rows("project.create") if row.target_id == made["project_id"]]
    assert [row.payload.get("canal") for row in created] == ["mcp"], "the route's row names the door"
    calls = [row for row in await audit_rows("mcp.call") if row.target_id == "create_project"]
    assert calls and calls[-1].payload["write"] is True


async def test_a_refusal_of_the_route_reaches_the_model_in_its_words_and_leaves_nothing(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    token = await token_of(app, ADMIN, "mcp:write")
    existing = (await _call(app, token, "create_project", name="Billing", slug="billing-api"))["result"]
    assert existing["isError"] is True
    assert existing["content"][0]["text"] == (
        "409 State conflict: project `billing-api` already exists in northwind"
    )
    reserved = (await _call(app, token, "create_project", name="Mine", slug="personal-mine"))["result"]
    assert reserved["isError"] is True
    assert reserved["content"][0]["text"].startswith("422 Unprocessable entity: `personal-mine` is reserved")
    unknown = (await _call(app, token, "create_project", name="X", organisation="elsewhere"))["result"]
    assert unknown["content"][0]["text"] == (
        "organisation `elsewhere` not found, or you may not create projects in it"
    )
    made = [row.target_id for row in await audit_rows("project.create")]
    assert made == [project["id"]], "nothing was made"


# -- describe_project ----------------------------------------------------------------------------------


async def test_describe_project_says_how_it_is_set_up_and_what_the_reader_may_do(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    reader = await token_of(app, ADMIN, "mcp:read")
    admin_view = (await _call(app, reader, "describe_project", project="northwind:billing-api"))["result"]
    assert admin_view["isError"] is False, admin_view
    described = admin_view["structuredContent"]
    assert described["repositories"][0]["url"] == "https://github.com/northwind/billing-api.git"
    assert described["tracker"] == "internal"
    assert described["default_workflow"] and described["default_workflow"] in {
        w["name"] for w in described["workflows"]
    }
    assert described["routing"]["strategy"] == "labels"
    assert all(described["you_may"].values()), described["you_may"]

    await add_member(client, MEMBER, "viewer", project="billing-api")
    viewer = await token_of(app, MEMBER, "mcp:read")
    viewer_view = (await _call(app, viewer, "describe_project", project="northwind:billing-api"))["result"][
        "structuredContent"
    ]
    assert viewer_view["your_role"] == "viewer"
    may = viewer_view["you_may"]
    assert not (may["write_workflows_and_routing"] or may["change_settings"] or may["manage_members"]), may
