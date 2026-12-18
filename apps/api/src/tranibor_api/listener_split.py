# SPDX-License-Identifier: Apache-2.0
"""Two listeners, two doors: the run's API is served on a port of its own (ADR 0319, #1061).

`/api/v1/internal/*` is what a runner, a hosted session's pod, the per-run egress proxy and the workers
call with a token of their own. The rest of the API is what browsers, identity providers, the gateway and
webhook senders call, through proxies whose `X-Forwarded-For` the rate limit believes
(`TRANIBOR_TRUSTED_PROXY_CIDRS`). Runner pods run agent code and have addresses inside the private ranges
that list names: while both doors shared a port, a runner could call `/api/v1/webhooks/*` with a forged
`X-Forwarded-For` and spend a provider's budget.

With `TRANIBOR_INTERNAL_PORT` set, the process listens on two ports (`serve.py`) and this middleware tells
them apart by the local port of the connection (`scope["server"]`), which no client writes:

- on the internal port, only `/api/v1/internal` is served (and nothing proxied is believed: the rate
  limit never sees another path there); any other path is the 404 of an unknown route;
- on the public port, `/api/v1/internal` is the 404 of an unknown route, unless
  `TRANIBOR_INTERNAL_ALSO_ON_PUBLIC_PORT` (the upgrade's transition) says it is still served, and logs it.

Without `TRANIBOR_INTERNAL_PORT` (the default, and the compose installs') there is one listener and this
changes nothing.

What it is not: a network wall. A runner that can reach the public port still reaches it; that is the
chart's NetworkPolicy, which admits the runners to the internal port alone.
"""

from __future__ import annotations

from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from .config import get_settings
from .internal_api_guard import PREFIX
from .logging import get_logger

logger = get_logger("tranibor.listener_split")


def _internal(path: str) -> bool:
    return path == PREFIX or path.startswith(f"{PREFIX}/")


class ListenerSplit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        settings = get_settings()
        server = scope.get("server")
        if scope["type"] not in {"http", "websocket"} or not settings.internal_port or not server:
            await self.app(scope, receive, send)
            return
        on_internal_port = server[1] == settings.internal_port
        is_internal = _internal(scope["path"])
        if on_internal_port == is_internal:
            await self.app(scope, receive, send)
            return
        if not on_internal_port and settings.internal_also_on_public_port:
            logger.warning("internal_api.on_public_port", path_prefix="/".join(scope["path"].split("/")[:5]))
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await WebSocketClose()(scope, receive, send)
            return
        # What the router answers for a path it does not know, byte for byte.
        await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, send)


def install_listener_split(app: FastAPI) -> None:
    app.add_middleware(ListenerSplit)
