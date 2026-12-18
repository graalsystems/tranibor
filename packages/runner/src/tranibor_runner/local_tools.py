# SPDX-License-Identifier: Apache-2.0
"""The platform's tools server, served by the runner itself.

POURQUOI
--------
`report_finding`, `ask_human`, `request_scope_change` and the tool catalogue are exposed
to the agent by an MCP server on **localhost**. This server used to live in a *sidecar*, which
exists only with Tekton: with the `k8s_job` executor, the agent pod has **only one container**.
Nobody was listening on the announced port, and the agent ended up with no tool at all, while
believing it had some, since its `StageInput` promised it the address.

It is the worst of both worlds: the agent tries, fails silently, and falls back on what it
can do alone. On the 2026-09-24 bench, this looked like "autonomous" agents; they were
agents deprived of their tools.

The runner therefore starts it itself when the announced address is local and nothing answers.
A sidecar, if there is one, keeps control: we do not replace what works.
"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from .client import InternalClient

if TYPE_CHECKING:
    from tranibor_tools_mcp.bridge import Bridge


def _local_address(url: str) -> tuple[str, int] | None:
    """Is the announced address on the loopback? Returns (host, port) if so."""
    parts = urlparse(url)
    if parts.hostname not in {"localhost", "127.0.0.1"}:
        return None
    return (parts.hostname, parts.port or 80)


async def _already_answers(host: str, port: int) -> bool:
    """Is someone already listening? A sidecar keeps control."""
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=1.0)
    except (OSError, TimeoutError):
        return False
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    return True


async def start_if_absent(
    url: str, client: InternalClient, *, max_findings: int = 5, bridge: Bridge | None = None
) -> Any:
    """Start the tools server on `url` if nothing answers there. Returns what is needed to stop it.

    Returns `None` when there is nothing to do: remote address, or sidecar already in place.
    A failure at startup is not fatal: the agent will lose its tools, which is already the
    case today, but the step goes on and the journal says so. `bridge`, when the run is offered
    tool scripts (ADR 0122), is served by the same server, on the same port: a sidecar in place
    serves its own.
    """
    address = _local_address(url)
    if address is None:
        return None
    host, port = address
    if await _already_answers(host, port):
        return None

    import uvicorn
    from tranibor_tools_mcp.app import create_app
    from tranibor_tools_mcp.server import McpServer
    from tranibor_tools_mcp.tools import ToolContext

    # The server shares the runner's client: same run token, same scope. It needs
    # nothing else, and above all no provider credential.
    app = create_app(McpServer(client, ToolContext(max_findings=max_findings)), bridge=bridge)
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    for _ in range(50):  # at most 5 s: the pod starts fast, the agent waits
        if await _already_answers(host, port):
            return (server, task)
        await asyncio.sleep(0.1)
    server.should_exit = True
    return None


async def _socket_answers(path: str) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_unix_connection(path), timeout=1.0)
    except (OSError, TimeoutError):
        return False
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    return True


def _fresh_socket_directory(path: Path) -> None:
    """The socket's directory, the runner's only (0700), and no file left at its name."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


async def serve_bridge_on_socket(path: Path, bridge: Bridge) -> Any:
    """Serves the tool bridge alone (`/bridge/v1/...`, no MCP route, no other tool) on a Unix socket at
    `path`, for a recipe's script in the `make` job (ADR 0334 §2): no port, so nothing reaches it but what
    can open the file, and its directory is the runner's own (mode 0700). Returns what `stop` needs, or
    `None` when it did not answer within 5 s (the script then finds no bridge and says so)."""
    import uvicorn
    from fastapi import FastAPI
    from tranibor_tools_mcp.bridge import mount

    _fresh_socket_directory(path)
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    async def source() -> Bridge:
        return bridge

    mount(app, source)
    server = uvicorn.Server(uvicorn.Config(app, uds=str(path), log_level="warning"))
    task = asyncio.create_task(server.serve())
    for _ in range(50):
        if await _socket_answers(str(path)):
            return (server, task)
        await asyncio.sleep(0.1)
    server.should_exit = True
    return None


async def stop(handle: Any) -> None:
    if handle is None:
        return
    server, task = handle
    server.should_exit = True
    with contextlib.suppress(Exception):
        await asyncio.wait_for(task, timeout=5)
