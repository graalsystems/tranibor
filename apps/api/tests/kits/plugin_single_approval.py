# SPDX-License-Identifier: Apache-2.0
"""A listed signed plugin supply over the offline directory, a fake Kubernetes, the audit rows (ADR 0231)."""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi
from tranibor_api.services.plugin_sources import PluginGate, assess_plugin
from tranibor_api.services.plugin_supply import OfflineDirectory
from tranibor_core.plugins import Plugin

from ..test_plugin_sources import HELLO

ORG = "/api/v1/orgs/northwind"
INSTALL = {"source": "offline", "name": "hello", "version": "1.0.0"}
IDENTITY = "https://github.com/acme/agents/.github/workflows/release.yml@refs/heads/main"


class _Listed:
    """The offline directory, answering as a listed signed OCI release would."""

    def __init__(self, inner: OfflineDirectory) -> None:
        self.inner = inner

    def obtain(self, source: str, name: str, version: str | None) -> Any:
        return self.inner.obtain(source, name, version)

    @asynccontextmanager
    async def obtain_gated(
        self, source: str, name: str, version: str | None
    ) -> AsyncIterator[tuple[Plugin, PluginGate]]:
        async with self.inner.obtain(source, name, version) as plugin:
            gate = assess_plugin(plugin, single=True)
            yield (
                plugin,
                PluginGate(
                    gate.reasons, gate.skills, gate.waived, ("acme", IDENTITY) if gate.waived else None
                ),
            )

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


@pytest.fixture
def kube(tmp_path: Path) -> Iterator[FakeKubernetesApi]:
    from tranibor_adapters.plugin_servers import PluginServerRuntime
    from tranibor_api.services.plugin_servers import use_plugin_runtime, use_plugin_transport
    from tranibor_api.services.plugin_supply import use_plugin_supply

    root = tmp_path / "plugins"
    shutil.copytree(HELLO, root / "hello" / "1.0.0")
    use_plugin_supply(_Listed(OfflineDirectory(root)))
    api = FakeKubernetesApi()
    use_plugin_runtime(PluginServerRuntime(api, "tranibor-plugins"))
    yield api
    use_plugin_runtime(None)
    use_plugin_transport(None)
    use_plugin_supply(None)


async def _actions() -> list[tuple[str, dict[str, Any]]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(AuditLog).order_by(AuditLog.id))).scalars()
        return [(r.action, dict(r.payload)) for r in rows if r.action.startswith("plugin.")]
