# SPDX-License-Identifier: Apache-2.0
"""The HTTP sidecar of the `choregos-tools` MCP server (endpoint `/mcp`), and the tool bridge
(`/bridge/v1`, ADR 0122) when the run is offered tool scripts."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Awaitable, Callable, MutableMapping
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from . import bridge as tool_bridge
from .bridge import ApiJournal, Bridge, StageInputBridge
from .client import InternalClient
from .server import McpServer
from .tools import ToolContext

_state: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if "server" in _state:
        # Already injected: the runner serves these tools itself when no sidecar does (the
        # `k8s_job` executor has a single container). It then brings ITS client, already
        # authenticated with the run's token; creating a second one would be a second identity.
        yield
        return
    token = os.environ.get("TRANIBOR_RUN_TOKEN", "")
    client = InternalClient(
        os.environ.get("TRANIBOR_API_URL", "http://localhost:8000/api/v1/internal"),
        os.environ.get("TRANIBOR_RUN_ID", ""),
        token,
    )
    _state["client"] = client
    _state["server"] = McpServer(
        client, ToolContext(max_findings=int(os.environ.get("TRANIBOR_MAX_FINDINGS", "5")))
    )
    # The sidecar is not told its run's input: the bridge reads it from the API on first use.
    _state["bridge"] = StageInputBridge(client, ApiJournal(client), secrets=(token,))
    yield
    await client.aclose()


Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


class BodyBeforeAnswer:
    """Every request's body is read whole before any route answers it, up to the bridge's bound.

    A client sends its headers and its body in two writes. An answer given on the headers alone (a 404 of a
    route this run does not serve, a refused digest) closes the connection before the body lands; the body
    then reaches a closed socket, and the kernel answers it with a reset, which the client reads in place of
    the answer (#3183). A body declared or grown past `MAX_BODY_BYTES` is left to the bridge, which refuses it
    unread."""

    def __init__(self, app: Callable[[Message, Receive, Send], Awaitable[None]]) -> None:
        self.app = app

    async def __call__(self, scope: Message, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or _declared_too_large(scope):
            await self.app(scope, receive, send)
            return
        read: list[Message] = []
        size = 0
        while True:
            message = await receive()
            read.append(message)
            if message["type"] != "http.request":
                break
            size += len(message.get("body", b""))
            if not message.get("more_body", False) or size > tool_bridge.MAX_BODY_BYTES:
                break

        async def replayed() -> Message:
            return read.pop(0) if read else await receive()

        await self.app(scope, replayed, send)


def _declared_too_large(scope: Message) -> bool:
    for name, value in scope.get("headers", ()):
        if name.lower() == b"content-length":
            return value.isdigit() and int(value) > tool_bridge.MAX_BODY_BYTES
    return False


async def _sidecar_bridge() -> Bridge | None:
    source = _state.get("bridge")
    return None if source is None else await source()


def create_app(server: McpServer | None = None, bridge: Bridge | None = None) -> FastAPI:
    """The sidecar's application. With `server` injected, the runner serves it itself, and the tool
    bridge only when it hands one over: it knows its run's input. The sidecar (no `server`) always has
    the bridge's routes, and serves the bridge when the run's input, read from the API, offers it."""
    if server is not None:
        _state["server"] = server
    app = FastAPI(title="choregos-tools", version="1.0.0", lifespan=lifespan)
    app.add_middleware(BodyBeforeAnswer)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/mcp")
    async def mcp(request: Request) -> Response:
        """One JSON-RPC message per request; a notification is accepted without a body (202).

        The Streamable HTTP transport wants 202 for a notification; the sidecar used to answer
        204, which clients tolerate although the protocol does not allow it.
        """
        server: McpServer = _state["server"]
        message = await request.json()
        if isinstance(message, list):  # JSON-RPC batch
            responses = [r for r in [await server.handle(m) for m in message] if r is not None]
            return JSONResponse(responses)
        response = await server.handle(message)
        if response is None:
            return Response(status_code=202)
        return JSONResponse(response)

    if bridge is not None:

        async def offered() -> Bridge | None:
            return bridge

        tool_bridge.mount(app, offered)
    elif server is None:
        tool_bridge.mount(app, _sidecar_bridge)
    return app


app = create_app()


def main() -> None:
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",  # the sidecar listens on the pod's loopback only
        port=int(os.environ.get("TRANIBOR_TOOLS_PORT", "7777")),
        log_level="warning",
    )


if __name__ == "__main__":
    main()
