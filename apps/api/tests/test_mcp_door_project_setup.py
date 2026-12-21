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
            sources=["https://github.com/northwind/agents", "https://github.com/northwind/docs"],
        )
    )["result"]
    assert result["isError"] is False, result
    made = result["structuredContent"]
    assert made["project"] == "northwind:tranibor-agents", "the slug comes from the name"
    assert made["tracker"] == "internal"
    assert [(r["url"], r["primary"]) for r in made["sources"]] == [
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
    assert described["sources"][0]["url"] == "https://github.com/northwind/billing-api.git"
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


# -- workflows (S100-03) ---------------------------------------------------------------------------------


def _workflow(name: str) -> str:
    """A workflow of the core's (`default-simple` names the `software-delivery` plugin's gates and step
    effects, which a deployment without its extension refuses), named `name`."""
    from tranibor_testkit.workflows import CORE_SIMPLE

    return CORE_SIMPLE.replace("name: core-simple", f"name: {name}", 1)


def _broken(name: str) -> str:
    """A transition from a state the workflow does not have."""
    broken = _workflow(name).replace("    from: inbox", "    from: nowhere", 1)
    assert broken != _workflow(name)
    return broken


async def _versions(client: AsyncClient, project: dict[str, Any], name: str) -> list[int]:
    await as_user(client, ADMIN)
    listed = await client.get(f"/api/v1/projects/{project['id']}/workflows/{name}/versions")
    return [row["version"] for row in listed.json()["items"]] if listed.status_code == 200 else []


async def test_a_contributor_checks_a_workflow_but_is_not_offered_to_save_one(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    await add_member(client, MEMBER, "contributor", project="billing-api")
    token = await token_of(app, MEMBER, "mcp:write")
    names = await _names(app, token)
    assert "validate_workflow" in names
    assert not names & {"save_workflow", "set_workflow_routing"}, "workflow:write is a project owner's"
    called = await _call(app, token, "save_workflow", project="northwind:billing-api", yaml=_workflow("x"))
    assert called["error"]["code"] == -32602


async def test_validate_workflow_lists_the_errors_with_their_paths_and_saves_nothing(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    token = await token_of(app, ADMIN, "mcp:read")
    broken = _broken("human-tasks")
    found = (await _call(app, token, "validate_workflow", project="northwind:billing-api", yaml=broken))[
        "result"
    ]
    assert found["isError"] is False, found
    assert found["structuredContent"]["valid"] is False
    assert found["structuredContent"]["errors"], "the errors are returned"
    assert "nothing was saved" in found["content"][0]["text"]
    sound = (
        await _call(
            app, token, "validate_workflow", project="northwind:billing-api", yaml=_workflow("human-tasks")
        )
    )["result"]["structuredContent"]
    assert sound["valid"] is True and sound["name"] == "human-tasks"
    assert await _versions(client, project, "human-tasks") == []


async def test_save_workflow_refuses_an_invalid_one_with_its_errors_and_saves_a_valid_one_through_the_route(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    token = await token_of(app, ADMIN, "mcp:write")
    broken = _broken("human-tasks")
    refused = (await _call(app, token, "save_workflow", project="northwind:billing-api", yaml=broken))[
        "result"
    ]
    assert refused["isError"] is True
    assert refused["content"][0]["text"].startswith("Not saved: the workflow has errors")
    assert "- error " in refused["content"][0]["text"], "the dry run's own list"
    assert await _versions(client, project, "human-tasks") == []

    saved = (
        await _call(
            app, token, "save_workflow", project="northwind:billing-api", yaml=_workflow("human-tasks")
        )
    )["result"]
    assert saved["isError"] is False, saved
    assert (
        saved["structuredContent"]["name"] == "human-tasks" and saved["structuredContent"]["active"] is True
    )
    assert saved["structuredContent"]["console_url"].endswith("/p/billing-api/workflows/human-tasks")
    assert len(await _versions(client, project, "human-tasks")) == 1
    rows = [row for row in await audit_rows("workflow.put") if row.payload.get("name") == "human-tasks"]
    assert [row.payload.get("canal") for row in rows] == ["mcp"]


async def test_a_stale_base_version_is_refused_in_the_routes_words(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    token = await token_of(app, ADMIN, "mcp:write")
    first = (
        await _call(
            app, token, "save_workflow", project="northwind:billing-api", yaml=_workflow("human-tasks")
        )
    )["result"]["structuredContent"]
    again = (
        await _call(
            app,
            token,
            "save_workflow",
            project="northwind:billing-api",
            yaml=_workflow("human-tasks"),
            base_version=first["version"],
        )
    )["result"]["structuredContent"]
    stale = (
        await _call(
            app,
            token,
            "save_workflow",
            project="northwind:billing-api",
            yaml=_workflow("human-tasks"),
            base_version=first["version"],
        )
    )["result"]
    assert stale["isError"] is True
    assert stale["content"][0]["text"] == (
        f"409 State conflict: `human-tasks` has changed: you were editing version {first['version']}, "
        f"the active one is {again['version']}"
    )


async def test_set_workflow_routing_sends_human_tasks_to_their_workflow_through_the_route(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    token = await token_of(app, ADMIN, "mcp:write")
    described = (await _call(app, token, "describe_project", project="northwind:billing-api"))["result"]
    default = described["structuredContent"]["default_workflow"]
    rule = {"when": {"item_type": "human-task"}, "workflow": "human-tasks"}
    inactive = (
        await _call(
            app, token, "set_workflow_routing", project="northwind:billing-api", default=default, rules=[rule]
        )
    )["result"]
    assert inactive["isError"] is True and inactive["content"][0]["text"].startswith("422 "), inactive
    await _call(app, token, "save_workflow", project="northwind:billing-api", yaml=_workflow("human-tasks"))
    routed = (
        await _call(
            app, token, "set_workflow_routing", project="northwind:billing-api", default=default, rules=[rule]
        )
    )["result"]
    assert routed["isError"] is False, routed
    assert '{"item_type": "human-task"} → human-tasks' in routed["content"][0]["text"]

    await as_user(client, ADMIN)
    stored = (await client.get(f"/api/v1/projects/{project['id']}/workflow-routing")).json()
    assert stored["default"] == default
    assert stored["rules"] == [
        {"when": {"labels_any": [], "labels_all": [], "item_type": "human-task"}, "workflow": "human-tasks"}
    ]
    assert [row.payload.get("canal") for row in await audit_rows("workflow.routing")] == ["mcp"]
