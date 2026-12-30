"""The notes profile of the fixtures, and the instances that implement it (ADR 0224 §4, S86-04)."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"
PROFILE = "notes/notes@1"
FIXTURES = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "profiles"
TOOLS: list[dict[str, Any]] = [
    {
        "name": name,
        "description": name,
        "inputSchema": {"type": "object"},
        "annotations": {"readOnlyHint": True},
    }
    for name in ("get_provider", "list_notes", "add_note", "purge_notes")
]


@pytest.fixture
def notes_installed(tmp_path: Path) -> Iterator[None]:
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    shutil.copytree(FIXTURES / "notes", root / "notes" / "1.0.0")
    use_plugin_supply(OfflineDirectory(root))
    yield
    use_plugin_supply(None)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    fake = FakeMcpServer(tools=[dict(t) for t in TOOLS], token="cle")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", fake)
    monkeypatch.setenv("CONNECTOR_TEST_CLE", "cle")
    yield fake


async def _instance(client: AsyncClient, name: str, *, implements: list[str] | None = None) -> None:
    """A connector that carries what a plugin server's connector keeps, its operations open."""
    from sqlalchemy import select
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    body = {
        "name": name,
        "type": "mcp",
        "config": {"url": f"https://{name}.test/mcp"},
        "secret_refs": {"token": "env:CONNECTOR_TEST_CLE"},
    }
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/{name}/discover")).status_code == 200
    for tool in TOOLS:
        policy = "allowed"
        opened = await client.patch(
            f"{ORG}/connectors/{name}/operations/{tool['name']}", json={"policy": policy}
        )
        assert opened.status_code == 200, opened.text
    async with session_scope() as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == name))).scalar_one()
        row.secret_refs = {**row.secret_refs, "_server_token": "env:CONNECTOR_TEST_CLE"}
        row.plugin_server = {
            "plugin": "notes",
            "url": f"https://{name}.test/mcp",
            "implements": [PROFILE] if implements is None else implements,
            "operations": {
                t["name"]: {"access": "write" if t["name"] in ("add_note", "purge_notes") else "read"}
                for t in TOOLS
            },
        }


async def _install_notes(client: AsyncClient) -> None:
    installed = await client.post(
        f"{ORG}/plugins/install", json={"source": "offline", "name": "notes", "version": "1.0.0"}
    )
    assert installed.status_code == 201, installed.text


async def _agent(client: AsyncClient, entries: list[dict[str, Any]]) -> None:
    created = await client.post(
        f"{ORG}/agents",
        json={"slug": "rangeur", "display_name": "Rangeur", "spec": {"mcp_servers": entries}},
    )
    assert created.status_code == 201, created.text


async def _run(project: dict[str, Any]) -> tuple[str, dict[str, str]]:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key="northwind/x#1", title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(
            Run(
                id="run-profile-1",
                work_item_id=item.id,
                project_id=project["id"],
                stage_role="plan",
                transition_id="t-plan",
                status="running",
                agent_slug="rangeur",
                agent_version=1,
            )
        )
    token = mint_run_token(
        "run-profile-1", project_slug="billing-api", work_item_key="northwind/x#1", ttl_minutes=30
    )
    return "/api/v1/internal/runs/run-profile-1/tools", {"Authorization": f"Bearer {token}"}


async def _names(client: AsyncClient, base: str, headers: dict[str, str]) -> list[str]:
    listed = (await client.get(base, headers=headers)).json()["tools"]
    return sorted(o["name"] for o in listed if o["name"] != "web_fetch")
