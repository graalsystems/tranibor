# SPDX-License-Identifier: Apache-2.0
"""How a vendor's CLI that holds its person's token reaches its vendor from a pod of the platform (ADR 0306,
ADR 0307): through a tunnel of the runner's own loopback where the pod has an egress proxy, as an agent in
its own container does. The proxy's credentials stay with the runner, and the tunnel opens on the vendor's
hosts only.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from tranibor_contracts import Permissions
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_core.placement import PROVIDER_HOSTS

from .config import RunnerSettings
from .egress import PROXY_VARIABLES, authenticate_proxy_env
from .loopback.connect import ConnectProxy, upstream_proxy


@dataclass(frozen=True, slots=True)
class _VendorOnly:
    """The vendor's hosts, and nothing else."""

    permissions: Permissions


async def _silent(_: str, __: dict[str, Any]) -> None:
    return None


@contextlib.asynccontextmanager
async def vendor_tunnel(
    settings: RunnerSettings, provider: SubscriptionProvider
) -> AsyncIterator[dict[str, str]]:
    """The proxy variables the CLI starts with, while the runner's loopback tunnel serves them; none where the
    pod has no egress proxy."""
    environ = {**os.environ, **authenticate_proxy_env(os.environ, settings.run_id, settings.run_token)}
    upstream = upstream_proxy(environ)
    if not upstream:
        yield {}
        return
    hosts = _VendorOnly(Permissions(allow_domains=list(PROVIDER_HOSTS[provider]), egress="listed"))
    proxy = ConnectProxy(hosts, _silent, upstream=upstream)
    server = await asyncio.start_server(proxy.handle, "127.0.0.1", 0)
    try:
        url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        yield dict.fromkeys(PROXY_VARIABLES, url)
    finally:
        server.close()


__all__ = ["vendor_tunnel"]
