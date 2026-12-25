"""A project's owner builds a workflow through the MCP door, without an administrator's hand (S100-08).

Each tool calls the REST route's own function as the person: a contributor is not offered the writes, the
refusals are the route's, and the audit rows carry `canal: mcp`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import add_member
from .kits.mcp_admin_kit import audit_rows, mint_token, rpc

HELLO = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "hello"
OWNER, MEMBER = "owner@northwind.dev", "lea@northwind.dev"
PROJECT = "northwind:billing-api"
WRITES = {"set_project_connector", "save_agent", "update_project", "deactivate_workflow", "archive_project"}
WORKFLOW = """
apiVersion: tranibor/v1
kind: Workflow
metadata: {name: side-work, version: 1}
initial: ready
states:
  ready: {display: Ready, kind: wait}
  done: {display: Done, terminal: true}
actors:
  editor: {type: human, group: editors}
transitions:
  - {id: t-done, from: ready, to: done, by: editor}
"""


async def _tools(app: Any, token: str) -> set[str]:
    return {t["name"] for t in (await rpc(app, token, "tools/list"))["result"]["tools"]}


async def _call(app: Any, token: str, tool: str, /, **arguments: Any) -> Any:
    answer = await rpc(app, token, "tools/call", {"name": tool, "arguments": arguments})
    assert "result" in answer, answer
    return answer["result"]


async def _done(app: Any, token: str, tool: str, /, **arguments: Any) -> dict[str, Any]:
    result = await _call(app, token, tool, **arguments)
    assert not result.get("isError"), result["content"][0]["text"]
    return dict(result["structuredContent"])


@pytest.fixture
async def owner(app: Any, client: AsyncClient, project: dict[str, Any]) -> str:
    """A person who owns the project and administers nothing."""
    await add_member(client, OWNER, "project_owner", project="billing-api")
    return await mint_token(app, OWNER, "mcp:write")


async def test_an_owner_is_offered_the_writes_and_a_contributor_only_the_reads(
    app: Any, client: AsyncClient, owner: str
) -> None:
    assert await _tools(app, owner) >= WRITES | {"browse_library", "list_connectors", "request_mcp_server"}
    await add_member(client, MEMBER, "contributor", project="billing-api")
    seen = await _tools(app, await mint_token(app, MEMBER, "mcp:write"))
    assert not seen & WRITES and {"browse_library", "list_connectors", "request_mcp_server"} <= seen
    reader = await _tools(app, await mint_token(app, OWNER, "mcp:read"))
    assert not reader & (WRITES | {"request_mcp_server"}), "a write needs mcp:write"


async def test_an_owner_turns_a_connector_on_and_reads_what_it_opens(
    app: Any, client: AsyncClient, owner: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CONNECTOR_ENTRA_CLIENT_SECRET", "connector-secret")
    body = {"name": "entra-acme", "type": "entra", "config": {"tenant_id": "acme", "client_id": "acme"},
            "secret_refs": {"client_secret": "env:CONNECTOR_ENTRA_CLIENT_SECRET"},
            "availability": "selected_projects"}  # fmt: skip
    created = await client.post("/api/v1/orgs/northwind/connectors", json=body)
    assert created.status_code == 201, created.text

    (before,) = (await _done(app, owner, "list_connectors", project=PROJECT))["connectors"]
    assert not before["enabled"] and before["you_may_switch_it"] and before["operations"] == []
    await _done(app, owner, "set_project_connector", project=PROJECT, connector="entra-acme", enabled=True)
    (after,) = (await _done(app, owner, "list_connectors", project=PROJECT))["connectors"]
    assert after["enabled"] and "create_user" in {o["operation"] for o in after["operations"]}
    await _done(app, owner, "set_project_connector", project=PROJECT, connector="entra-acme", enabled=False)
    (again,) = (await _done(app, owner, "list_connectors", project=PROJECT))["connectors"]
    assert not again["enabled"]
    unknown = await _call(
        app, owner, "set_project_connector", project=PROJECT, connector="nowhere", enabled=True
    )
    assert unknown["isError"] and "404" in unknown["content"][0]["text"]


async def test_an_owner_writes_the_projects_agent_then_its_next_version(
    app: Any, client: AsyncClient, owner: str
) -> None:
    bare = await _call(app, owner, "save_agent", project=PROJECT, slug="post-writer")
    assert bare["isError"] and "instructions" in bare["content"][0]["text"]
    first = await _done(
        app, owner, "save_agent", project=PROJECT, slug="post-writer",
        instructions="Write one post.", workspace="none",
    )  # fmt: skip
    assert first["created"] and first["version"] == 1
    second = await _done(
        app, owner, "save_agent", project=PROJECT, slug="post-writer", instructions="Write two posts."
    )
    assert not second["created"] and second["version"] == 2
    read = (await client.get("/api/v1/orgs/northwind/agents/post-writer")).json()
    latest = next(v for v in read["versions"] if v["version"] == 2)
    assert read["scope"] == "project" and read["project"] == "billing-api"
    assert latest["spec"]["instructions"] == "Write two posts." and latest["spec"]["workspace"] == "none"

    found = await _done(app, owner, "browse_library", kind="agents", query="post-writer")
    assert [a["name"] for a in found["found"]] == ["post-writer"] and found["found"][0]["available"]


async def test_the_library_says_what_is_installed_and_how_to_ask_for_the_rest(
    app: Any, client: AsyncClient, owner: str
) -> None:
    servers = await _done(app, owner, "browse_library", kind="mcp_servers")
    wanted = next(s for s in servers["found"] if not s["available"])
    assert "request_mcp_server" in wanted["use_it"] and servers["total"] >= len(servers["found"])
    asked = await _done(app, owner, "request_mcp_server", entry_id=wanted["name"], reason="to publish posts")
    assert asked["status"] == "requested"
    both = await _call(app, owner, "request_mcp_server", entry_id=wanted["name"], url="https://mcp.acme.test")
    assert both["isError"] and "name one server" in both["content"][0]["text"]
    assert (await _done(app, owner, "browse_library", kind="plugins"))["kind"] == "plugins"
    wrong = await _call(app, owner, "browse_library", kind="everything")
    assert wrong["isError"]


async def test_a_plugin_that_is_not_installed_is_found_and_asked_for(
    app: Any, client: AsyncClient, owner: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_core.plugins import pack

    pack(HELLO, tmp_path / "hello-1.0.0.tar.gz")
    monkeypatch.setenv("TRANIBOR_PLUGINS_OFFLINE", str(tmp_path))
    reset_settings_cache()
    (offered,) = (await _done(app, owner, "browse_library", kind="plugins", query="hello"))["found"]
    assert not offered["available"] and "request_mcp_server, `plugin: hello`" in offered["use_it"]
    asked = await _done(app, owner, "request_mcp_server", plugin="hello", reason="to greet")
    assert (asked["status"], asked["plugin"]) == ("requested", "hello")


async def test_an_owner_renames_the_project_and_retires_a_workflow(
    app: Any, client: AsyncClient, project: dict[str, Any], owner: str
) -> None:
    renamed = await _done(app, owner, "update_project", project=PROJECT, name="Content")
    assert renamed["name"] == "Content" and renamed["project"] == PROJECT, "the slug does not move"
    assert (await _call(app, owner, "update_project", project=PROJECT))["isError"]

    await _done(app, owner, "save_workflow", project=PROJECT, yaml=WORKFLOW)
    read = await _done(app, owner, "describe_workflow", project=PROJECT, name="side-work", source=True)
    assert read["yaml"].strip() == WORKFLOW.strip() and read["base_version"] == 1
    plain = await _done(app, owner, "describe_workflow", project=PROJECT, name="side-work")
    assert "yaml" not in plain, "only on request"

    default = (await _done(app, owner, "describe_project", project=PROJECT))["default_workflow"]
    kept = await _call(app, owner, "deactivate_workflow", project=PROJECT, name=default)
    assert kept["isError"] and "default workflow" in kept["content"][0]["text"]
    await _done(app, owner, "deactivate_workflow", project=PROJECT, name="side-work")
    left = await _done(app, owner, "describe_project", project=PROJECT)
    assert "side-work" not in {w["name"] for w in left["workflows"]}
    (row,) = await audit_rows("workflow.deactivate")
    assert row.payload["canal"] == "mcp"
