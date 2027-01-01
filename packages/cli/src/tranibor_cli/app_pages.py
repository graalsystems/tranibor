# SPDX-License-Identifier: Apache-2.0
"""A partner's own page in `tranibor app preview` (S112-48): a second port, so that the page has another
origin than the app, standing for the platform's content host (ADR 0301, ADR 0391 point 5).

The policy, the theme's style and where it goes are `tranibor_core.page_policy`'s, the content host's own.
The shell around the page and the headers of a library are copied from `tranibor_api.content.headers`, which
the CLI does not carry (a test compares them byte for byte). The libraries are the platform's closed list,
copied beside the renderer by `apps/web/scripts/build-app-preview.mts`.

**What is added: the refusals are said.** Beside the enforced policy goes the same one as
`Content-Security-Policy-Report-Only`, with the address of this server: the browser blocks what it blocks on
the platform, and tells the terminal. What the page wrote in a report is printed as letters only.

The page is hostile here as it is there, and the person's machine is what runs it: this server listens on
127.0.0.1, answers its own `Host` only, gives a page to a frame only, and serves the page's address, the
listed libraries and nothing of the disk.
"""

from __future__ import annotations

import json
import secrets
import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from typing import Any, Final
from urllib.parse import parse_qs, urlsplit

from tranibor_core.page_policy import (
    DENIED_FEATURES,
    PageMode,
    app_page_headers,
    page_style,
    with_style,
)
from tranibor_core.plugins import apps as app_files

from .app_world import RefusedError, World

HOST: Final = "127.0.0.1"
#: The manifest's name of the library a page speaks to its app with (`content/libraries.APP`).
PAGE_LIBRARY: Final = "app"
#: `content/look.FONTS`: the families the style names, by the manifest's name of their file.
FONTS: Final = (
    ("Geist Variable", "@fontsource-variable/geist"),
    ("Geist Mono Variable", "@fontsource-variable/geist-mono"),
)
#: Addresses kept, refusals said for one of them, and the longest report read.
KEPT: Final = 32
MAX_SAID: Final = 30
MAX_REPORT: Final = 64 * 1024
_ALLOW: Final = "; ".join(f"{feature} 'none'" for feature in DENIED_FEATURES)
_PERMISSIONS: Final = ", ".join(f"{feature}=()" for feature in DENIED_FEATURES)
#: A report-only policy ignores these two, and a browser's console says so at every page.
_NOT_WATCHED: Final = ("sandbox", "frame-ancestors")
_WHY: Final = {
    "connect-src": "a page reaches no server: it asks its app, with App.*",
    "script-src": (
        "only the page's own inline scripts (by their digest) and the /libs/ files its markup names run: "
        "no script made while the page runs, no `eval`"
    ),
    "img-src": "a picture is `data:` or a `blob:` made from App.file",
    "media-src": "a sound or a film is `data:` or a `blob:` made from App.file",
    "font-src": "a font is `data:` or one of /libs/",
    "style-src": "a style is written in the page",
    "frame-src": "a page does not leave its frame and holds none",
    "form-action": "a form posts nowhere: send with App.start or App.decide",
}
_REFUSAL: Final = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Not available</title></head>'
    b"<body><p>This page is not available. Open the screen again.</p></body></html>"
)


def _shipped(name: str) -> bytes:
    return (files("tranibor_cli") / "app_preview" / name).read_bytes()


def libraries() -> Mapping[str, Mapping[str, str]]:
    """The platform's closed list, by file: what `/libs/` serves."""
    listed = json.loads(_shipped("libs/manifest.json"))["libraries"]
    return {entry["file"]: entry for entry in listed}


def shell_document(origin: str, token: str, mode: PageMode | None) -> bytes:
    """`content.headers.shell_document`: no script, and one frame that gives the page nothing."""
    query = f"?mode={mode}" if mode else ""
    address = escape(f"{origin}/p/{token}{query}", quote=True)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Page</title>'
        "<style>html,body{margin:0;height:100%}iframe{display:block;border:0;width:100%;height:100%}</style>"
        f'</head><body><iframe title="Page" src="{address}" sandbox="allow-scripts" '
        f'referrerpolicy="no-referrer" allow="{escape(_ALLOW, quote=True)}"></iframe></body></html>'
    ).encode()


def shell_headers(origin: str, console: str) -> dict[str, str]:
    """`content.headers.shell_headers`: only the content origin in the frame, whoever navigates it."""
    return {
        "Content-Security-Policy": (
            f"default-src 'none'; style-src 'unsafe-inline'; frame-src {origin}; frame-ancestors {console}"
        ),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "Permissions-Policy": _PERMISSIONS,
        "X-DNS-Prefetch-Control": "off",
        "Vary": "Sec-Fetch-Dest",
    }


def library_headers() -> dict[str, str]:
    """`content.headers.library_headers`: a page's origin is opaque, so it asks across origins."""
    return {
        "Access-Control-Allow-Origin": "*",
        "Cache-Control": "public, max-age=31536000, immutable",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }


def watched(policy: str, address: str) -> str:
    """`policy` (one or several, separated by commas) as a report-only one that reports to `address`."""
    return ", ".join(
        "; ".join(
            [d for d in one.split("; ") if d.split(" ")[0] not in _NOT_WATCHED] + [f"report-uri {address}"]
        )
        for one in policy.split(", ")
    )


def _letters(value: object, most: int = 200) -> str:
    """A text of the page's own, as it may be printed: no control, no bidirectional or invisible character."""
    said = "".join(c for c in str(value)[: most + 1] if c.isprintable())
    return said[:most] + ("…" if len(said) > most else "")


@dataclass
class _Open:
    """One address: the page as it was read when the app asked for it."""

    ref: str
    content: bytes
    digests: tuple[str, ...]
    libraries: tuple[str, ...]
    colour: str | None
    said: set[tuple[str, str, str]] = field(default_factory=set)


class PageHost(ThreadingHTTPServer):
    """The preview's content host."""

    daemon_threads = True

    def __init__(self, console: str, say: Callable[[str], None], *, narrow: bool = False) -> None:
        super().__init__((HOST, 0), _Handler)
        self.console, self.say, self.narrow = console, say, narrow
        self.lock = threading.Lock()
        self._open: OrderedDict[str, _Open] = OrderedDict()
        self._said_once: set[str] = set()

    @property
    def authority(self) -> str:
        return f"{HOST}:{self.server_address[1]}"

    @property
    def origin(self) -> str:
        return f"http://{self.authority}"

    def once(self, line: str) -> None:
        with self.lock:
            if line in self._said_once:
                return
            self._said_once.add(line)
        self.say(line)

    def off(self, why: str) -> RefusedError:
        """409, as the platform's: the app draws the screen's blocks."""
        self.once(why)
        return RefusedError(409, why, "pages_off")

    def open(self, world: World, screen_id: str) -> dict[str, Any]:
        """The address of `screen_id`'s page: what `POST …/screens/{screen}/page` answers."""
        ref = world.screen_of(screen_id).get("page")
        if ref is None:
            raise RefusedError(409, "this screen has no page of its own", "pages_off")
        if self.narrow:
            # The page asks the window at the top for its channel, which here holds the narrow frame.
            raise self.off("--width draws a screen's blocks, not its page: narrow the browser instead")
        try:
            page = app_files.read_page(world.root, ref)
            content = app_files._bytes_of(world.root, ref, app_files.MAX_PAGE_BYTES)
        except app_files.AppFileError as refused:
            raise self.off("; ".join(refused.problems)) from None
        served = libraries()
        named = [served.get(path.removeprefix("/libs/")) for path in page.libraries]
        unknown = [
            path
            for path, found in zip(page.libraries, named, strict=True)
            if found is None or path.endswith(".woff2")
        ]
        if unknown:
            raise self.off(f"{ref}: a library the platform does not serve: {', '.join(unknown)[:200]}")
        version = next((one["version"] for one in named if one and one["name"] == PAGE_LIBRARY), "")
        if not version:
            file = next(name for name, one in served.items() if one["name"] == PAGE_LIBRARY)
            self.once(
                f"{ref}: the page does not load /libs/{file}, so it cannot ask its app for a channel: after "
                "8 seconds the app draws the screen's blocks in its place, as on the platform"
            )
        token = secrets.token_urlsafe(24)
        with self.lock:
            self._open[token] = _Open(
                ref, content, page.inline_scripts, page.libraries, world.example.get("colour")
            )
            while len(self._open) > KEPT:
                self._open.popitem(last=False)
        expires = datetime.now(UTC) + timedelta(minutes=5)
        return {"url": f"{self.origin}/s/{token}", "expires_at": expires.isoformat(), "library": version}

    def found(self, token: str) -> _Open | None:
        with self.lock:
            return self._open.get(token)

    def document(self, page: _Open, mode: PageMode | None) -> bytes:
        theme = json.loads(_shipped("theme.json"))
        by_name = {entry["name"]: file for file, entry in reversed(list(libraries().items()))}
        style = page_style(
            {"light": theme["light"], "dark": theme["dark"]},
            mode,
            accent=page.colour,
            fonts={family: by_name[name] for family, name in FONTS if name in by_name},
        )
        return with_style(page.content, style)

    def refused(self, page: _Open, report: Mapping[str, Any]) -> None:
        """One report of the browser, said once."""
        directive = _letters(report.get("effective-directive") or report.get("violated-directive"), 60)
        directive = directive.split(" ")[0]
        blocked = _letters(report.get("blocked-uri") or "inline")
        line = _letters(report.get("line-number") or "", 9)
        with self.lock:
            what = (directive, blocked, line)
            if what in page.said or len(page.said) > MAX_SAID:
                return
            page.said.add(what)
            full = len(page.said) > MAX_SAID
        if full:
            self.say(f"{page.ref}: more refusals, not shown: open the screen again to see them")
            return
        why = _WHY.get(directive.removesuffix("-elem").removesuffix("-attr"), "the policy does not allow it")
        where = f", line {line}" if line else ""
        self.say(f"{page.ref}: refused by the page's policy ({directive}): {blocked}{where}. {why}")


class _Handler(BaseHTTPRequestHandler):
    server: PageHost
    protocol_version = "HTTP/1.1"
    server_version = "preview"
    sys_version = ""
    timeout = 60

    def log_message(self, format: str, *args: Any) -> None:
        """Silent: an address holds the page's token."""

    def _send(self, status: int, body: bytes, kind: str, headers: Mapping[str, str] | None = None) -> None:
        self.send_response(status)
        for name, value in (headers or {"X-Content-Type-Options": "nosniff"}).items():
            self.send_header(name, value)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _no(self, status: int) -> None:
        self.close_connection = True  # a body may be left unread
        self._send(status, b"Refused", "text/plain; charset=utf-8")

    def _ours(self) -> bool:
        return self.headers.get_all("Host") == [self.server.authority]

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        if not self._ours():
            self._no(403)
            return
        asked = urlsplit(self.path)
        kind, _, name = asked.path.removeprefix("/").partition("/")
        if kind == "libs" and (library := libraries().get(name)) is not None:
            media = "font/woff2" if name.endswith(".woff2") else "text/javascript; charset=utf-8"
            self._send(200, _shipped(f"libs/{library['file']}"), media, library_headers())
            return
        page = self.server.found(name) if kind in ("s", "p") else None
        if page is None or self.headers.get_all("Sec-Fetch-Dest") != ["iframe"]:
            self._send(404, _REFUSAL, "text/html; charset=utf-8")
            return
        mode: PageMode | None = None
        said = parse_qs(asked.query).get("mode", [])
        if said == ["light"]:
            mode = "light"
        elif said == ["dark"]:
            mode = "dark"
        origin, console = self.server.origin, self.server.console
        if kind == "s":
            body = shell_document(origin, name, mode)
            headers = shell_headers(origin, console)
        else:
            body = self.server.document(page, mode)
            headers = app_page_headers(origin, console, page.digests, page.libraries)
        report = watched(headers["Content-Security-Policy"], f"{origin}/report/{name}")
        headers["Content-Security-Policy-Report-Only"] = report
        self._send(200, body, "text/html; charset=utf-8", headers)

    def do_POST(self) -> None:
        if not self._ours():
            self._no(403)
            return
        kind, _, token = urlsplit(self.path).path.removeprefix("/").partition("/")
        page = self.server.found(token) if kind == "report" else None
        if page is None:
            self._no(404)
            return
        # No other site can send this type without a preflight, which nothing here answers.
        if self.headers.get_content_type() != "application/csp-report":
            self._no(415)
            return
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError:
            self._no(400)
            return
        if not 0 <= length <= MAX_REPORT or self.headers.get("Transfer-Encoding"):
            self._no(413)
            return
        try:
            report = json.loads(self.rfile.read(length))["csp-report"]
            self.server.refused(page, dict(report))
        except (ValueError, KeyError, TypeError, RecursionError):
            self._no(400)
            return
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()
