# SPDX-License-Identifier: Apache-2.0
"""The content host (ADR 0301 points 3 to 7): what answers under `TRANIBOR_CONTENT_ORIGIN`.

The same process serves the API and the content host, told apart by the `Host` header alone and before any
other middleware: a request for the content host never reaches the API's routes, its CORS, its session or
its log of paths (a page's address is in its path). It meets this module, which knows three paths:

- `/s/{token}`: the shell, a static document of the platform whose one frame holds the page;
- `/p/{token}`: the page, in the colours of its organisation (`look.py`); a report's is the platform's own
  (`report.py`), under a policy that runs its renderer and nothing else; an inert page's runs no script at all
  (ADR 0338 §5); an MCP server's own interface is served as the server wrote it, under a policy that names the
  domains it was granted (ADR 0353);
- `/libs/{file}`: a script or a font of the closed list (`libraries.py`);
- `/libs/theme/{org}/{sha256}.woff2`: a face of the title font the organisation's theme declares
  (`theme_fonts.py`, S102-15), and nothing else.

Anything else is a 404. It answers GET and HEAD, reads no cookie, sets none and never redirects: nothing
below is handed the request's headers but its `Sec-Fetch-Dest`. Conversely nothing here is a route of the
API: under any other name, these paths are what the API's router makes of them, a 404.

The one thing an address may add to its token is `?mode=light` or `?mode=dark`, the console's own mode, which
chooses between two sets of colours. Any other query is ignored.

**Which requests are the content host's.** Every `Host` line is read, in lower case, without its port or its
final dot; one that names the content host is enough. The port is left out because a cookie ignores it. A
request without a `Host` is the API's, as a probe by address is. `X-Forwarded-Host` is not read: a client
writes it, and the console's relay of `/api/v1` sends the name the console was opened under, which on a
laptop may be the content host's own `127.0.0.1`. So a proxy in front must keep `Host`.

**Where a page comes from.** `PageResolver` turns a token into what it opens, or nothing: the API installs
`services.artifact_pages.resolve`, which asks everything again at each request. `FontResolver` turns a face's
address into its bytes, or nothing: the API installs `services.artifact_pages.theme_font`.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose
from tranibor_core.page_policy import PageScripts, app_page_headers

from ..config import Settings, get_settings
from ..internal_api_guard import hostname
from ..logging import get_logger
from ..metrics import http_requests
from ..theme import Mode
from . import headers as policy
from . import libraries, look, theme_fonts
from .address import keep_addresses_out_of_server_logs
from .interface_sources import InterfaceSources
from .libraries import Library
from .origin import ContentOrigin, console_origin

logger = get_logger("tranibor.content")

#: `/s/{token}` and `/p/{token}`: one segment, of the characters a signed value is made of.
_FRAME = re.compile(r"/(s|p)/([A-Za-z0-9_.-]{1,4096})")
_LIBRARY = re.compile(r"/libs/([^/]+)")
_HTML = "text/html; charset=utf-8"
_TEXT = "text/plain; charset=utf-8"


@dataclass(frozen=True, slots=True)
class ContentPage:
    """What one token opens. `console_origin` is the only origin that may frame its shell: the console's,
    or the custom host (ADR 0175) the page was asked from. `document` reads the page's bytes, checked
    against their digest, in the colours of the mode it is given (`None`: the browser's preference), and is
    called for `/p/` only; `None` is refused as an unknown token is. `renderer` is the file of the renderer a
    report's page loads (S97-06): such a page is served under `headers.report_headers`, which runs that script
    and nothing else. `inert` is a page refused only for its sources (ADR 0338 §5): its shell's frame and its
    own policy (`headers.inert_headers`) run no script. `interface` is the page of an MCP server's own
    interface (ADR 0353), with the domains it was granted: its shell carries its messages to the console.
    `app` is a partner's page of an app (S112-40), with the scripts its policy names one by one."""

    console_origin: str
    document: Callable[[Mode | None], Awaitable[bytes | None]]
    renderer: str | None = None
    inert: bool = False
    interface: InterfaceSources | None = None
    app: PageScripts | None = None


#: A token to what it opens, `None` for anything it does not open. It is given the token and nothing else of
#: the request: what it needs to know of the person and their session is signed in it (ADR 0301 point 6).
PageResolver = Callable[[str], Awaitable[ContentPage | None]]
#: A face's address (`<org>` and the digest of `/libs/theme/<org>/<digest>.woff2`) to its bytes, `None` for
#: one the theme of `<org>` does not declare.
FontResolver = Callable[[str, str], Awaitable[bytes | None]]


def is_content_request(scope: Scope, origin: ContentOrigin) -> bool:
    return any(hostname(line) == origin.host for line in Headers(scope=scope).getlist("host"))


def made_by_a_frame(scope: Scope) -> bool:
    """The browser says a frame asked (`Sec-Fetch-Dest: iframe`), once: absent or anything else is not one."""
    return Headers(scope=scope).getlist("sec-fetch-dest") == ["iframe"]


def _mode(scope: Scope) -> Mode | None:
    asked = parse_qs(scope.get("query_string", b"").decode("latin-1")).get("mode", [])
    return look.mode_of(asked[0]) if len(asked) == 1 else None


def pages_availability(settings: Settings) -> dict[str, Any]:
    """Whether a page written by a model can run here, and what is missing when it cannot (`pages` in
    `GET /edition`). The origin is not said: the console's own environment gives it one."""
    runs = settings.content_origin_declared is not None
    return {"available": runs, "reason": None if runs else "no_content_origin"}


def announce(settings: Settings) -> None:
    """Say once, at start-up, whether this deployment runs pages, and what is missing when it does not."""
    origin = settings.content_origin_declared
    if origin is not None:
        logger.info("content_origin.declared", origin=origin.value)
        return
    logger.info(
        "content_origin.none",
        detail="no page written by a model runs on this deployment: an html artifact stays a download and "
        "a diagram stays text until TRANIBOR_CONTENT_ORIGIN (`global.contentOrigin` in the chart) names a "
        "host of its own",
    )


class ContentHost:
    """ASGI: the content host's requests to the small application below, every other to the API."""

    def __init__(
        self,
        app: ASGIApp,
        pages: PageResolver,
        library: Mapping[str, Library] | None = None,
        fonts: FontResolver | None = None,
    ) -> None:
        self.app = app
        self.pages = pages
        self.fonts = fonts
        self.library = libraries.load() if library is None else library

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        settings = get_settings()
        origin = settings.content_origin_declared
        if origin is None or not is_content_request(scope, origin):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await WebSocketClose()(scope, receive, send)
            return
        family, response = await self._answer(scope, origin, console_origin(settings.public_url))
        # The family, never the path: a page's address opens it for as long as it lives.
        logger.info("content.request", path=family, method=scope["method"], status=response.status_code)
        http_requests.labels(scope["method"], f"content:{family}", str(response.status_code)).inc()
        await response(scope, receive, send)

    async def _answer(self, scope: Scope, origin: ContentOrigin, console: str) -> tuple[str, Response]:
        path, method = str(scope["path"]), str(scope["method"])
        readable, head = method in {"GET", "HEAD"}, method == "HEAD"
        outside = policy.refusal_headers(origin.value, console, frame_only=False)
        not_allowed = _response(405, b"Method Not Allowed", _TEXT, outside | {"Allow": "GET, HEAD"}, head)
        if frame := _FRAME.fullmatch(path):
            part, token = frame.groups()
            family = f"/{part}/{{token}}"
            return family, await self._frame(scope, part, token, origin, console) if readable else not_allowed
        if face := theme_fonts.ROUTE.fullmatch(path):
            if not readable:
                return "/libs/theme/{file}", not_allowed
            data = await self._face(*face.groups())
            if data is None:
                return "/libs/theme/{file}", _response(404, b"Not Found", _TEXT, outside, head)
            served = _response(200, data, theme_fonts.MEDIA_TYPE, policy.library_headers(), head)
            return "/libs/theme/{file}", served
        asked = _LIBRARY.fullmatch(path)
        library = self.library.get(asked.group(1)) if asked else None
        if library is None:
            return "/*", _response(404, b"Not Found", _TEXT, outside, head)
        served = _response(200, library.content, library.media_type, policy.library_headers(), head)
        return "/libs/{file}", served if readable else not_allowed

    async def _face(self, key: str, digest: str) -> bytes | None:
        if self.fonts is None:
            return None
        try:
            return await self.fonts(key, digest)
        except Exception:
            logger.exception("content.theme_font_failed", path="/libs/theme/{file}")
            return None

    async def _frame(
        self, scope: Scope, part: str, token: str, origin: ContentOrigin, console: str
    ) -> Response:
        """The shell or the page a token opens, or the refusal, the same whatever the reason."""
        head = scope["method"] == "HEAD"
        served = None
        if made_by_a_frame(scope):
            try:
                served = await self._page(part, token, origin, _mode(scope))
            except Exception:
                # A refusal like the others outside; the cause is here, without the address.
                logger.exception("content.page_failed", path=f"/{part}/{{token}}")
        if served is None:
            return _response(404, policy.REFUSAL, _HTML, policy.refusal_headers(origin.value, console), head)
        body, headers = served
        return _response(200, body, _HTML, headers, head)

    async def _page(
        self, part: str, token: str, origin: ContentOrigin, mode: Mode | None
    ) -> tuple[bytes, dict[str, str]] | None:
        page = await self.pages(token)
        if page is None:
            return None
        if page.interface is not None and part == "s":
            relay = libraries.relay_of(self.library)
            return (
                policy.interface_shell_document(origin.value, token, page.console_origin, relay),
                policy.interface_shell_headers(origin.value, page.console_origin, relay),
            )
        if part == "s":
            return policy.shell_document(origin.value, token, mode, inert=page.inert), policy.shell_headers(
                origin.value, page.console_origin
            )
        document = await page.document(mode)
        if document is None:
            return None
        if page.app is not None:
            return document, app_page_headers(
                origin.value, page.console_origin, page.app.digests, page.app.libraries
            )
        if page.interface is not None:
            return document, policy.interface_headers(origin.value, page.console_origin, page.interface)
        if page.renderer is not None:
            return document, policy.report_headers(origin.value, page.console_origin, page.renderer)
        if page.inert:
            return document, policy.inert_headers(origin.value, page.console_origin)
        return document, policy.page_headers(origin.value, page.console_origin)


def _response(status: int, body: bytes, media_type: str, headers: dict[str, str], head: bool) -> Response:
    """The answer, or for a HEAD its headers alone, the length the body has included."""
    return Response(
        b"" if head else body,
        status_code=status,
        media_type=media_type,
        headers=headers | {"Content-Length": str(len(body))},
    )


def install_content_host(app: FastAPI, pages: PageResolver, fonts: FontResolver | None = None) -> None:
    """Add the content host to the API. Call it LAST: the middleware added last is the outermost, and this
    one must meet a request before the session, CORS or the request log do. The server's own log is kept from
    the addresses too, whether or not an origin is declared. A theme's faces are read through `app` itself,
    as a browser reads them (`theme_fonts.api_reader`)."""
    keep_addresses_out_of_server_logs()
    theme_fonts.use_reader(theme_fonts.api_reader(app, get_settings().api_url))
    app.add_middleware(ContentHost, pages=pages, library=libraries.load(), fonts=fonts)
