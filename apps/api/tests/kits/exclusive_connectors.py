"""The scene of a reserved connector (ADR 0393): remote `mcp` connectors on one fake server, told apart by
the token each sends, and an agent's run in a project."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from ..agent_scopes_kit import as_user

ORG = "/api/v1/orgs/northwind"
ADMIN = "admin@northwind.dev"
TOOLS: list[dict[str, Any]] = [
    {"name": "search_news", "description": "read", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object"}},
    {"name": "get_article", "description": "read", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object"}},
]  # fmt: skip


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(t) for t in TOOLS], accepts=lambda _bearer: True)
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    yield server


async def _declare(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """A remote `mcp` connector, discovered, its operations open; its token is its own name."""
    await as_user(client, ADMIN)
    variable = f"CONNECTOR_{name.upper().replace('-', '_')}_TEST"
    monkeypatch.setenv(variable, f"token-of-{name}")
    body = {"name": name, "type": "mcp", "config": {"url": f"https://{name}.test/mcp"},
            "secret_refs": {"token": f"env:{variable}"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/{name}/discover")).status_code == 200
    for tool in TOOLS:
        opened = await client.patch(
            f"{ORG}/connectors/{name}/operations/{tool['name']}", json={"policy": "allowed"}
        )
        assert opened.status_code == 200, opened.text


async def _reserve(name: str, project: dict[str, Any], serves_as: str | None = None) -> None:
    """What `createPluginServerInstance` writes for a reserved instance."""
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == name))).scalar_one()
        row.exclusive_project_id, row.serves_as = project["id"], serves_as
        row.availability = "selected_projects"


async def _agent(client: AsyncClient, connector: str) -> None:
    await as_user(client, ADMIN)
    spec = {"mcp_servers": [{"connector": connector, "tools": ["*"]}]}
    created = await client.post(
        f"{ORG}/agents", json={"slug": "caller", "display_name": "Caller", "spec": spec}
    )
    assert created.status_code == 201, created.text


async def _run(project: dict[str, Any]) -> tuple[str, dict[str, str]]:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    run_id, key = f"run-{project['slug']}", f"northwind/{project['slug']}#1"
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key=key, title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(
            Run(id=run_id, work_item_id=item.id, project_id=project["id"], stage_role="plan",
                transition_id="t-plan", status="running", agent_slug="caller", agent_version=1)
        )  # fmt: skip
    token = mint_run_token(run_id, project_slug=project["slug"], work_item_key=key, ttl_minutes=30)
    return f"/api/v1/internal/runs/{run_id}/tools", {"Authorization": f"Bearer {token}"}


async def _tools(client: AsyncClient, run: tuple[str, dict[str, str]]) -> list[str]:
    listed = await client.get(run[0], headers=run[1])
    assert listed.status_code == 200, listed.text
    return sorted(t["name"] for t in listed.json()["tools"] if t["name"] != "web_fetch")


async def _call(client: AsyncClient, run: tuple[str, dict[str, str]], tool: str) -> Any:
    return await client.post(f"{run[0]}/{tool}", headers=run[1], json={})


def _tokens(server: Any) -> list[str]:
    """The bearer of every `tools/call` the fake server received."""
    return [h["authorization"].removeprefix("Bearer ") for m, h, _ in server.received if m == "tools/call"]


async def _workflow_call(project: dict[str, Any], connector: str) -> Any:
    """A workflow's `connector.call`, as the `ActionWorkflow` plays it."""
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, call_of_operation

    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        action = Action(
            org_id=row.org_id, project_id=row.id, kind="x", title="x", params={}, effects=[],
            status="approved", proposed_by={"kind": "agent", "id": "caller"}, justification="x",
            origin="workflow",
        )  # fmt: skip
        session.add(action)
        await session.flush()
        return await call_of_operation(EffectContext(session, action, row), connector, "search_news", {})
