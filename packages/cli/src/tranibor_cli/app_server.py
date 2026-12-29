# SPDX-License-Identifier: Apache-2.0
"""The local server of `tranibor app preview` (S112-42): the built renderer and the app's routes, answered
from memory, and the plugin's files watched.

It listens on 127.0.0.1 only. A page open in the person's browser must not read nor drive it: a `Host` that
is not this server's own name and port is refused (DNS rebinding), so is a request another site sends
(`Origin`, `Sec-Fetch-Site`), and no address of a request is ever turned into a path of the disk."""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Callable
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from tranibor_core.plugins import apps as app_files

from .app_pages import PageHost
from .app_world import ORG, PNG, Problem, ProblemsError, RefusedError, World

HOST = "127.0.0.1"
MAX_BODY = 16 * 1024 * 1024
#: Files looked at by the watcher, at most: a plugin holds far fewer.
MAX_WATCHED = 5_000
_SKIPPED = {"node_modules", "__pycache__", "dist", "build"}
#: The committed output of `apps/web/scripts/build-app-preview.mts`: these files and no other are served.
ASSETS = {
    "app.js": "text/javascript; charset=utf-8",
    "app.css": "text/css; charset=utf-8",
    "geist.woff2": "font/woff2",
    "LICENSES.txt": "text/plain; charset=utf-8",
}
_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "font-src 'self'; connect-src 'self'; media-src blob:; frame-src 'self' blob:; "
        "frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
    ),
}
_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Preview</title>
<link rel="stylesheet" href="/_preview/app.css">
<script src="/_preview/app.js" defer></script>
</head>
<body><div id="root"></div></body>
</html>
"""
_FRAME = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Preview at {width} px</title></head>
<body style="margin:0;display:flex;justify-content:center;background:#808080">
<iframe title="App at {width} px" src="{src}" style="width:{width}px;height:100vh;border:0"></iframe>
</body>
</html>
"""


def asset(name: str) -> bytes:
    return (files("tranibor_cli") / "app_preview" / name).read_bytes()


def snapshot(root: Path) -> tuple[tuple[str, int, int], ...]:
    """What changes when a file of the plugin is saved: each file's path, time and size."""
    found: list[tuple[str, int, int]] = []
    for folder, folders, names in os.walk(root):
        folders[:] = sorted(f for f in folders if not f.startswith(".") and f not in _SKIPPED)
        for name in sorted(names):
            path = os.path.join(folder, name)
            try:
                stat = os.lstat(path)
            except OSError:  # removed while it was listed
                continue
            found.append((path, stat.st_mtime_ns, stat.st_size))
            if len(found) >= MAX_WATCHED:
                return tuple(found)
    return tuple(found)


class Preview:
    """The world as the last save left it: a valid one, or what is wrong with the files."""

    def __init__(self, root: Path, load: Callable[[], World], said: Callable[[str], None]) -> None:
        self.root, self._load, self.said = root, load, said
        self.lock = threading.RLock()
        self.version = 0
        self.world: World | None = None
        self.problems: list[Problem] = []
        self._seen: tuple[tuple[str, int, int], ...] | None = None
        self.refresh()

    def refresh(self) -> None:
        """Reads the plugin again when a file changed; what was decided in memory starts anew."""
        with self.lock:
            now = snapshot(self.root)
            if now == self._seen:
                return
            first, self._seen = self._seen is None, now
            self.version += 1
            try:
                self.world, self.problems = self._load(), []
            except ProblemsError as refused:
                self.world, self.problems = None, refused.problems
            except Exception as broken:  # data no rule foresaw: said, the server goes on
                where = Problem("plugin.yaml", 1, f"cannot be drawn: {type(broken).__name__}: {broken}")
                self.world, self.problems = None, [where]
            if self.problems:
                for p in self.problems:
                    self.said(f"{p.file}:{p.line}: {p.message}")
            elif not first:
                self.said("reloaded")

    def state(self) -> dict[str, Any]:
        self.refresh()
        with self.lock:
            world = self.world
            pages = {s["id"]: s["page"] for s in world.app["screens"] if "page" in s} if world else {}
            return {
                "version": self.version,
                "org": ORG,
                "app": world.slug if world else None,
                "problems": [{"file": p.file, "line": p.line, "message": p.message} for p in self.problems],
                "pages": pages,
            }


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, preview: Preview, *, width: int | None = None, port: int = 0) -> None:
        super().__init__((HOST, port), Handler)
        self.preview, self.width = preview, width
        #: The second port, a screen's own page is served from (another origin than the app's).
        self.pages = PageHost(f"http://{self.authority}", preview.said, narrow=width is not None)
        threading.Thread(target=self.pages.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()

    def server_close(self) -> None:
        if pages := getattr(self, "pages", None):  # absent when the port was taken
            pages.shutdown()
            pages.server_close()
        super().server_close()

    @property
    def authority(self) -> str:
        return f"{HOST}:{self.server_address[1]}"

    @property
    def url(self) -> str:
        return f"http://{self.authority}/"


class Handler(BaseHTTPRequestHandler):
    server: Server
    protocol_version = "HTTP/1.1"
    server_version = "preview"
    sys_version = ""
    timeout = 60

    def log_message(self, format: str, *args: Any) -> None:
        """Silent: the terminal says what is wrong with the files, not each request."""

    # ── answers ──

    def _send(
        self, status: int, body: bytes = b"", kind: str = "text/plain; charset=utf-8", **more: str
    ) -> None:
        self.send_response(status)
        headers = {**_HEADERS, **more}
        headers["Content-Security-Policy"] = headers["Content-Security-Policy"].replace(
            "frame-src 'self' blob:;", f"frame-src 'self' blob: {self.server.pages.origin};"
        )
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, value: Any) -> None:
        kind = "application/problem+json" if status >= 400 else "application/json"
        self._send(status, json.dumps(value, default=_plain).encode(), kind)

    def _refuse(self, status: int, detail: str) -> None:
        self.close_connection = True  # a body may be left unread
        self._json(status, {"status": status, "title": detail, "detail": detail})

    # ── who asks ──

    def _allowed(self, path: str) -> bool:
        """Only this server's own pages, and a person who types its address."""
        if self.headers.get_all("Host") != [self.server.authority]:
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{self.server.authority}":
            return False
        site = self.headers.get("Sec-Fetch-Site")
        data = path.startswith(("/api/", "/_preview/"))
        return not data or site is None or site in ("same-origin", "none")

    # ── routes ──

    def do_GET(self) -> None:
        self._handle("GET")

    def do_HEAD(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def _handle(self, method: str) -> None:
        asked = urlsplit(self.path)
        if not self._allowed(asked.path):
            self._refuse(403, "this preview answers its own pages only")
            return
        query = {name: values[0] for name, values in parse_qs(asked.query).items()}
        try:
            body = self._body() if method == "POST" else None
            self._route(method, asked.path, query, body)
        except RefusedError as refused:
            self._json(refused.status, refused.problem)
        except (ValueError, KeyError, TypeError, AttributeError):
            self._refuse(400, "not understood")

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= MAX_BODY or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise RefusedError(413, "too large")
        return self.rfile.read(length)

    def _route(self, method: str, path: str, query: dict[str, str], body: bytes | None) -> None:
        preview = self.server.preview
        if method == "GET" and path.startswith("/_preview/"):
            name = path.removeprefix("/_preview/")
            if name == "state":
                self._json(200, preview.state())
            elif name in ASSETS:
                self._send(200, asset(name), ASSETS[name])
            else:
                self._refuse(404, "not found")
            return
        if method == "GET" and path == "/":
            self._home()
            return
        if method == "GET" and re.fullmatch(rf"/a/{ORG}/[a-z0-9_-]+/(s(/[^/]*)?|account)", path):
            self._send(200, _PAGE.encode(), "text/html; charset=utf-8")
            return
        parts = [unquote(part) for part in path.split("/")[1:]]
        with preview.lock:
            world = preview.world
            if world is None:
                self._refuse(503, "the plugin's files are not valid")
            elif parts[:4] == ["api", "v1", "public", "apps"] and parts[4:] == [ORG, world.slug, "icon"]:
                self._send(200, _icon(world), "image/png")
            elif parts[:6] == ["api", "v1", "me", "apps", ORG, world.slug]:
                self._app(world, method, parts[6:], query, body)
            else:
                self._refuse(404, "not found")

    def _home(self) -> None:
        state = self.server.preview.state()
        src = f"/a/{ORG}/{state['app'] or 'app'}/s"
        if width := self.server.width:
            self._send(200, _FRAME.format(width=width, src=src).encode(), "text/html; charset=utf-8")
        else:
            self._send(302, Location=src)

    def _app(
        self, world: World, method: str, rest: list[str], query: dict[str, str], body: bytes | None
    ) -> None:
        """The routes of an app under `/me/apps/{org}/{app}`."""
        match method, rest:
            case "GET", []:
                self._json(200, world.me())
            case "GET", ["screens", screen]:
                self._json(200, world.read_screen(screen))
            case "GET", ["screens", screen, "blocks", block]:
                found = world.block_of(screen, block)
                self._json(200, world.read_block(screen, found, cursor=query.get("cursor")))
            case "GET", ["items", item]:
                self._json(200, world.read_card(query["screen"], query["block"], item))
            case "GET", ["items", item, "files", file]:
                one = world.file(query["screen"], query["block"], item, file)
                inline = one.media_type in ("image/png", "image/jpeg", "application/pdf")
                disposition = "inline" if inline else "attachment"
                self._send(200, one.data, one.media_type, Content_Disposition=disposition)
            case "GET", ["account"]:
                self._json(200, world.account())
            case "GET", ["push-subscriptions"]:
                self._json(200, {"public_key": None, "items": []})
            case "POST", ["items", item, "decisions"]:
                self._json(200, world.decide(item, json.loads(body or b"{}")))
            case "POST", ["screens", screen, "page"]:
                self._json(200, self.server.pages.open(world, screen))
            case "POST", ["starts"]:
                self._json(201, world.start(json.loads(body or b"{}")))
            case "POST", ["uploads"]:
                self._json(201, world.upload(*self._uploaded(body or b"")))
            case "POST", ["transcriptions"]:
                self._json(200, world.transcribe())
            case ("GET", ["events", "stream"]) | ("POST", ["sign-out"]):
                self._send(204)  # an `EventSource` stops here: the page asks `/_preview/state`
            case _:
                self._refuse(404, "not found")

    def _uploaded(self, body: bytes) -> tuple[str, str]:
        """The name and type of the file of a multipart body; its bytes are not kept."""
        head = f"Content-Type: {self.headers.get('Content-Type', '')}\r\n\r\n".encode("latin-1")
        for part in BytesParser(policy=HTTP).parsebytes(head + body).iter_parts():
            if name := part.get_filename():
                return str(name), part.get_content_type()
        raise RefusedError(422, "no file")


def _plain(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _icon(world: World) -> bytes:
    """The icon the app declares, checked as the validator does; a dot when it ships none."""
    ref = world.app["metadata"].get("icon")
    if not ref:
        return PNG
    app_files.read_icon(world.root, ref)
    return app_files._bytes_of(world.root, ref, app_files.MAX_ICON_BYTES)
