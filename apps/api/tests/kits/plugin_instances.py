"""A plugin's server with instances, for the tests that create them (S86-03): the `hello` fixture plugin in
two versions on a fake cluster, its installation and the connector rows it writes."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi
from tranibor_adapters.plugin_servers import PluginServerRuntime

from ..agent_scopes_kit import add_member, as_user

ORG = "/api/v1/orgs/northwind"
HELLO = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "plugins" / "hello"
INSTANCES = f"{ORG}/plugins/hello/servers/hello/instances"
SECOND = "second-admin@northwind.dev"


@pytest.fixture
def kube(tmp_path: Path) -> Iterator[FakeKubernetesApi]:
    from tranibor_api.services.plugin_servers import use_plugin_runtime, use_plugin_transport
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    shutil.copytree(HELLO, root / "hello" / "1.0.0")
    # 1.1.0: the same plugin whose server listens on another port, so an upgrade changes every Deployment.
    shutil.copytree(HELLO, root / "hello" / "1.1.0")
    manifest = root / "hello" / "1.1.0" / "plugin.yaml"
    manifest.write_text(manifest.read_text().replace("version: 1.0.0", "version: 1.1.0"))
    server = root / "hello" / "1.1.0" / "servers" / "hello.yaml"
    server.write_text(server.read_text().replace("port: 8080", "port: 9090"))
    for version in ("1.0.0", "1.1.0"):  # a server that needs its `greeting` before it runs: `unconfigured`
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


async def _approved(client: AsyncClient, asked: Any) -> None:
    assert asked.status_code == 202, asked.text
    await add_member(client, SECOND, "org_admin")
    await as_user(client, SECOND)
    approved = await client.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert approved.status_code == 200, approved.text
    await as_user(client, "admin@northwind.dev")


async def _install(client: AsyncClient) -> None:
    await _approved(
        client,
        await client.post(
            f"{ORG}/plugins/install", json={"source": "offline", "name": "hello", "version": "1.0.0"}
        ),
    )


async def _connector(name: str) -> Any:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return (await session.execute(select(OrgConnector).where(OrgConnector.name == name))).scalar_one()
