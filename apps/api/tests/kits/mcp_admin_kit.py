"""What the MCP administration tests share (ADR 0271): token, JSON-RPC call, audit rows, plugin supply."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi
from tranibor_adapters.plugin_servers import PluginServerRuntime

from .human_actor import _session

ORG = "/api/v1/orgs/northwind"
HELLO = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "plugins" / "hello"


async def mint_token(app: Any, email: str, *scopes: str) -> str:
    person = await _session(app, email)
    try:
        created = await person.post("/api/v1/me/tokens", json={"name": "claude-code", "scopes": list(scopes)})
        assert created.status_code == 201, created.text
        return str(created.json()["token"])
    finally:
        await person.aclose()


async def rpc(app: Any, token: str, method: str, params: dict[str, Any] | None = None) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as door:
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        response = await door.post(
            "/mcp",
            json=message,
            headers={"Authorization": f"Bearer {token}", "User-Agent": "claude-code/2.1"},
        )
        assert response.status_code == 200, response.text
        return response.json()


async def audit_rows(action: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars())


@pytest.fixture
def kube(tmp_path: Path) -> Iterator[FakeKubernetesApi]:
    """The `hello` plugin offline, 1.0.0 and 1.1.0, and a fake cluster for its server."""
    from tranibor_api.services.plugin_servers import use_plugin_runtime, use_plugin_transport
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    for version in ("1.0.0", "1.1.0"):
        shutil.copytree(HELLO, root / "hello" / version)
    manifest = root / "hello" / "1.1.0" / "plugin.yaml"
    manifest.write_text(manifest.read_text().replace("version: 1.0.0", "version: 1.1.0"))
    for version in ("1.0.0", "1.1.0"):  # a server that needs its `greeting` before it runs
        path = root / "hello" / version / "servers" / "hello.yaml"
        path.write_text(
            path.read_text().replace("  type: object\n", "  type: object\n  required: [greeting]\n", 1)
        )
    use_plugin_supply(OfflineDirectory(root))
    api = FakeKubernetesApi()
    use_plugin_runtime(PluginServerRuntime(api, "tranibor-plugins"))
    yield api
    use_plugin_runtime(None)
    use_plugin_transport(None)
    use_plugin_supply(None)
