# SPDX-License-Identifier: Apache-2.0
"""The content host (S95-14, ADR 0301 points 3 to 7), through the real application and its `Host` header.

The deployment these tests describe: a console on `app.example.com`, an API on `api.example.com`, and
`pages.example.net`, the host the pages a model writes are served from. What
opens a page, the resolver of the application, has its own tests (`test_artifact_pages.py`, S95-15): those
that show a page here give the host a resolver of their own.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import structlog
from fastapi.routing import APIRoute, iter_route_contexts
from httpx import ASGITransport, AsyncClient, Response
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from tranibor_api.config import reset_settings_cache
from tranibor_api.content import headers as policy
from tranibor_api.content import libraries
from tranibor_api.content.host import ContentHost, ContentPage
from tranibor_api.content.libraries import Library, LibraryError

from .conftest import login

CONTENT = "pages.example.net"
ORIGIN = f"https://{CONTENT}"
CONSOLE = "https://app.example.com"
API = "api.example.com"
FRAME = {"Sec-Fetch-Dest": "iframe"}
TOKEN = "eyJzdWIiOiJhIn0.c2lnbmVk-_"  # gitleaks:allow
MERMAID = Library("mermaid", "11.4.0", "mermaid-11.4.0.min.js", "0" * 64, "MIT", b"export default 1;\n")


@pytest.fixture
def declared(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name, value in {
        "TRANIBOR_PUBLIC_URL": CONSOLE,
        "TRANIBOR_API_URL": f"https://{API}",
        "TRANIBOR_CORS_ORIGINS": CONSOLE,
        "TRANIBOR_CONTENT_ORIGIN": ORIGIN,
    }.items():
        monkeypatch.setenv(name, value)
    reset_settings_cache()
    yield
    reset_settings_cache()


async def _on_content(client: AsyncClient, path: str, method: str = "GET", **headers: str) -> Response:
    return await client.request(method, path, headers={"Host": CONTENT, **headers})


class Pages:
    """A resolver: what each token opens, and what it was asked."""

    def __init__(self, **documents: bytes | None) -> None:
        self.documents = documents
        self.asked: list[str] = []
        self.modes: list[str | None] = []
        #: Whether what it opens is an inert page (ADR 0338 §5), as the resolver decides at each request.
        self.inert = False

    async def __call__(self, token: str) -> ContentPage | None:
        self.asked.append(token)
        if token not in self.documents:
            return None

        async def read(mode: str | None) -> bytes | None:
            self.modes.append(mode)
            return self.documents[token]

        return ContentPage(console_origin=CONSOLE, document=read, inert=self.inert)


@pytest.fixture
async def with_pages(app: Any, declared: None) -> AsyncIterator[tuple[AsyncClient, Pages]]:
    """The content host in front of the same application, with a resolver and one library."""
    pages = Pages(opens=b"<!doctype html><p>hello</p>", changed=None)
    host = ContentHost(app, pages=pages, library={MERMAID.file: MERMAID})
    async with AsyncClient(transport=ASGITransport(app=host), base_url="http://test") as http:
        yield http, pages


# ───────────────────────── the content host answers nothing else ─────────────────────────


def _every_route(app: Any) -> list[tuple[str, str]]:
    """`(method, path)` of everything the application serves, its routers', its doors' and its own."""
    found = {
        (method, context.path or "/")
        for context in iter_route_contexts(app.routes)
        for method in (context.methods or {"GET"})
    }
    return sorted((m, p.replace("{", "").replace("}", "").replace(":path", "")) for m, p in found)


async def test_every_route_of_the_application_is_a_404_on_the_content_host(app: Any, declared: None) -> None:
    routes = _every_route(app)
    paths = {path for _, path in routes}
    assert len(routes) > 400, "the routes are no longer read from the application"
    assert {"/healthz", "/readyz", "/metrics", "/docs", "/openapi.json", "/mcp", "/api/v1/me"} <= paths
    # An exception inside the API would surface here instead of a 404.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for method, path in routes:
            answer = await _on_content(client, path, method)
            assert answer.status_code == 404, (method, path, answer.status_code)
            assert answer.headers["content-security-policy"].startswith("sandbox; default-src 'none'")
            assert method == "HEAD" or answer.content == b"Not Found", (method, path)


async def test_the_api_still_answers_under_its_own_names(client: AsyncClient, declared: None) -> None:
    """The probes use the pod's address, the console its relay: none of them is the content host."""
    for host in (API, "app.example.com", "10.1.2.3:8000", "tranibor-api:8000", "localhost"):
        answer = await client.get("/healthz", headers={"Host": host})
        assert (answer.status_code, answer.json()) == (200, {"status": "ok"}), host


@pytest.mark.parametrize("path", [f"/s/{TOKEN}", f"/p/{TOKEN}", "/libs/mermaid-11.4.0.min.js", "/libs/x"])
async def test_the_three_paths_do_not_exist_under_another_name(
    with_pages: tuple[AsyncClient, Pages], path: str
) -> None:
    client, pages = with_pages
    unknown = await client.get("/no-such-route", headers={"Host": API, **FRAME})
    for host in (API, "app.example.com", "tranibor-api:8000", f"not{CONTENT}", f"a.{CONTENT}"):
        answer = await client.get(path, headers={"Host": host, **FRAME})
        assert (answer.status_code, answer.content) == (404, unknown.content), host
    assert pages.asked == []


async def test_without_a_content_origin_nothing_is_served(client: AsyncClient) -> None:
    for path in (f"/s/{TOKEN}", f"/p/{TOKEN}", "/libs/mermaid-11.4.0.min.js"):
        answer = await _on_content(client, path, **FRAME)
        assert (answer.status_code, answer.json()) == (404, {"detail": "Not Found"}), path
    assert (await _on_content(client, "/healthz")).status_code == 200, "a name like any other"


@pytest.mark.parametrize(
    "host",
    [CONTENT, "Pages.Example.NET", f"{CONTENT}.", f"{CONTENT}:443", f"{CONTENT}:8443", f"{CONTENT}.:443"],
)
async def test_the_host_is_read_whatever_its_case_port_and_final_dot(
    client: AsyncClient, declared: None, host: str
) -> None:
    """A browser sends the cookies of a host to each of its ports, and a final dot is the same machine."""
    answer = await client.get("/healthz", headers={"Host": host})
    assert (answer.status_code, answer.content) == (404, b"Not Found")


async def _raw(app: Any, headers: list[tuple[bytes, bytes]], path: str = "/healthz") -> int:
    """One GET with exactly these header lines (a client library adds a `Host` of its own)."""
    sent: list[dict[str, Any]] = []
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 8000),
    }

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Any) -> None:
        sent.append(message)

    await app(scope, receive, send)
    return int(sent[0]["status"])


async def test_a_missing_host_is_the_apis_and_one_line_among_two_is_enough(app: Any, declared: None) -> None:
    content = (b"host", CONTENT.encode())
    assert await _raw(app, []) == 200
    assert await _raw(app, [(b"host", b"")]) == 200
    assert await _raw(app, [content]) == 404
    assert await _raw(app, [(b"host", API.encode()), content]) == 404


async def test_x_forwarded_host_decides_nothing(with_pages: tuple[AsyncClient, Pages]) -> None:
    """A client writes it. It neither opens the content host under another name nor opens the API there."""
    client, pages = with_pages
    named = {"X-Forwarded-Host": CONTENT}
    assert (await client.get("/healthz", headers={"Host": API, **named})).status_code == 200
    assert (await client.get("/s/opens", headers={"Host": API, **named, **FRAME})).status_code == 404
    assert pages.asked == []
    assert (await _on_content(client, "/healthz", **{"X-Forwarded-Host": API})).status_code == 404


async def test_the_documents_host_answers_get_and_head_only(with_pages: tuple[AsyncClient, Pages]) -> None:
    client, pages = with_pages
    for path in ("/s/opens", "/p/opens", f"/libs/{MERMAID.file}"):
        got = await _on_content(client, path, **FRAME)
        head = await _on_content(client, path, "HEAD", **FRAME)
        assert (got.status_code, head.status_code, head.content) == (200, 200, b""), path
        assert dict(got.headers) == dict(head.headers), path
    pages.asked.clear()
    for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "PROPFIND"):
        for path in ("/s/opens", "/p/opens", f"/libs/{MERMAID.file}"):
            answer = await _on_content(client, path, method, **FRAME)
            assert (answer.status_code, answer.headers["allow"]) == (405, "GET, HEAD"), (method, path)
            assert "access-control-allow-origin" not in answer.headers
    assert pages.asked == []


async def _sent_by(scope: dict[str, Any], pages: Any = None) -> list[dict[str, Any]]:
    """What the middleware alone sends, over an application that must not be reached."""
    sent: list[dict[str, Any]] = []

    async def never(scope: Any, receive: Any, send: Any) -> None:
        raise AssertionError("the request reached the API")

    async def receive() -> dict[str, Any]:
        return {"type": "websocket.connect"}

    async def send(message: Any) -> None:
        sent.append(message)

    host = [(b"host", CONTENT.encode()), (b"sec-fetch-dest", b"iframe")]
    await ContentHost(never, pages=pages or Pages(), library={})({**scope, "headers": host}, receive, send)
    return sent


async def test_a_head_has_no_body_on_the_wire(declared: None) -> None:
    """Read below the test client, which drops the body of a HEAD itself."""
    sent = await _sent_by({"type": "http", "method": "HEAD", "path": f"/p/{TOKEN}"})
    assert [message["type"] for message in sent] == ["http.response.start", "http.response.body"]
    assert sent[1]["body"] == b""
    assert (b"content-length", str(len(policy.REFUSAL)).encode()) in sent[0]["headers"]


async def test_a_socket_never_reaches_the_api(declared: None) -> None:
    sent = await _sent_by({"type": "websocket", "path": "/api/v1/agent-sessions/x/stream"})
    assert [message["type"] for message in sent] == ["websocket.close"]


def test_a_socket_is_closed_on_the_content_host(app: Any, declared: None) -> None:
    with (
        TestClient(app) as client,
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/api/v1/agent-sessions/x/stream", headers={"Host": CONTENT}),
    ):
        pass


async def test_an_address_is_three_paths_and_nothing_near_them(
    with_pages: tuple[AsyncClient, Pages],
) -> None:
    client, pages = with_pages
    for path in ("/s/opens/", "/s/opens/x", "//s/opens", "/s/", "/S/opens", "/s/opens%0a", "/s/op%20ens"):
        answer = await _on_content(client, path, **FRAME)
        assert (answer.status_code, answer.content) == (404, b"Not Found"), path
    assert pages.asked == []


# ───────────────────────── no cookie, no redirect ─────────────────────────

ODD_PATHS = [
    "/",
    "//",
    "/s",
    "/s/",
    "/s//",
    f"/s/{TOKEN}/",
    f"//s/{TOKEN}",
    f"/s/{TOKEN}/x",
    f"/S/{TOKEN}",
    f"/s/{TOKEN}%0a",
    f"/s/{TOKEN}%2f",
    "/s/a%20b",
    "/p",
    "/p/",
    "/libs",
    "/libs/",
    "/api/v1/auth/login",
    "/api/v1/projects/",
    "/mcp/",
    "/docs/",
]


@pytest.mark.parametrize("path", [f"/s/{TOKEN}", f"/p/{TOKEN}", "/libs/unknown.js", *ODD_PATHS])
async def test_no_answer_sets_a_cookie_or_redirects(client: AsyncClient, declared: None, path: str) -> None:
    for headers in ({}, FRAME, {"Cookie": "tranibor_session=x; tranibor_oidc=y", **FRAME}):
        answer = await _on_content(client, path, **headers)
        assert answer.status_code == 404, path
        assert not {"set-cookie", "location", "refresh"} & set(answer.headers), path
        assert not [name for name in answer.headers if name.startswith("access-control-")], path


async def test_a_cookie_that_is_sent_changes_nothing_and_is_not_read(
    app: Any, org: str, monkeypatch: pytest.MonkeyPatch, with_pages: tuple[AsyncClient, Pages]
) -> None:
    from tranibor_api import doors

    async with AsyncClient(transport=ASGITransport(app=app), base_url=f"https://{API}") as signed_in:
        await login(signed_in, "admin@northwind.dev")
        cookie = {"Cookie": f"tranibor_session={signed_in.cookies['tranibor_session']}"}
    content, _ = with_pages
    api = {"Host": API, **cookie}
    assert (await content.get("/api/v1/me", headers=api)).status_code == 200, "the cookie is a live session"

    def read(*_: Any, **__: Any) -> None:
        raise AssertionError("a session was read")

    monkeypatch.setattr(doors, "read_session", read)
    with structlog.testing.capture_logs() as logs:
        assert (await content.get("/api/v1/me", headers=api)).status_code == 500, "the trap is on the way"
    assert logs[0]["event"] == "unhandled error"
    for path in ("/s/opens", "/p/opens", "/s/unknown", f"/libs/{MERMAID.file}", "/api/v1/me", "/"):
        without = await _on_content(content, path, **FRAME)
        sent = await _on_content(content, path, **cookie, **FRAME)
        assert (sent.status_code, sent.content) == (without.status_code, without.content), path
        assert dict(sent.headers) == dict(without.headers), path
        assert "set-cookie" not in sent.headers, path


async def test_the_address_of_a_page_is_not_logged(client: AsyncClient, declared: None) -> None:
    with structlog.testing.capture_logs() as logs:
        await _on_content(client, f"/s/{TOKEN}", **FRAME)
        await _on_content(client, "/api/v1/me?x=1")
    assert [(entry["event"], entry["path"]) for entry in logs] == [
        ("content.request", "/s/{token}"),
        ("content.request", "/*"),
    ]
    assert TOKEN not in json.dumps(logs)


# ───────────────────────── the shell and the page ─────────────────────────


@pytest.mark.parametrize("part", ["s", "p"])
async def test_the_refusal_of_a_token_the_application_does_not_know_says_nothing(
    client: AsyncClient, declared: None, part: str
) -> None:
    answer = await _on_content(client, f"/{part}/{TOKEN}", **FRAME)
    assert (answer.status_code, answer.content) == (404, policy.REFUSAL)
    assert answer.headers["content-type"] == "text/html; charset=utf-8"
    assert answer.headers["vary"] == "Sec-Fetch-Dest"
    assert b"<script" not in answer.content and TOKEN.encode() not in answer.content


async def test_every_refusal_is_the_same_answer(with_pages: tuple[AsyncClient, Pages]) -> None:
    """An unknown token, bytes that changed, a resolver that fails, a request no frame made: one answer."""
    client, _ = with_pages
    refused = await _on_content(client, "/p/unknown", **FRAME)
    assert refused.status_code == 404
    for path, headers in [
        ("/p/changed", FRAME),
        ("/p/opens", {}),
        ("/p/opens", {"Sec-Fetch-Dest": "document"}),
        ("/p/opens", {"Sec-Fetch-Dest": "empty"}),
        ("/p/opens", {"Sec-Fetch-Dest": "frame"}),
        ("/p/opens", {"Sec-Fetch-Dest": "iframe, iframe"}),
        ("/s/opens", {}),
        ("/s/unknown", FRAME),
    ]:
        answer = await _on_content(client, path, **headers)
        assert (answer.status_code, answer.content) == (404, refused.content), (path, headers)
        assert dict(answer.headers) == dict(refused.headers), (path, headers)

    async def fails(token: str) -> ContentPage | None:
        raise RuntimeError("the database is away")

    async with AsyncClient(
        transport=ASGITransport(app=ContentHost(client._transport.app, pages=fails)),  # type: ignore[attr-defined]
        base_url="http://test",
    ) as broken:
        with structlog.testing.capture_logs() as logs:
            answer = await _on_content(broken, "/p/opens", **FRAME)
    assert (answer.status_code, answer.content) == (404, refused.content)
    assert [(e["event"], e["path"]) for e in logs if e["log_level"] == "error"] == [
        ("content.page_failed", "/p/{token}")
    ]


async def test_a_request_no_frame_made_does_not_reach_the_resolver(
    with_pages: tuple[AsyncClient, Pages],
) -> None:
    client, pages = with_pages
    await _on_content(client, "/p/opens")
    await _on_content(client, "/s/opens", **{"Sec-Fetch-Dest": "document"})
    assert pages.asked == []
    await _on_content(client, "/s/opens", **FRAME)
    assert pages.asked == ["opens"]


async def test_the_shell_frames_the_page_and_the_page_is_its_document(
    with_pages: tuple[AsyncClient, Pages],
) -> None:
    client, pages = with_pages
    shell = await _on_content(client, "/s/opens", **FRAME)
    assert shell.status_code == 200
    assert f'src="{ORIGIN}/p/opens"' in shell.text
    # The console's mode goes down to the page, and nothing else of the query does.
    for query, passed, mode in (
        ("?mode=dark", "?mode=dark", "dark"),
        ("?mode=light&x=1", "?mode=light", "light"),
        ('?mode="><script>', "", None),
        ("?mode=light&mode=dark", "", None),
    ):
        framed = await _on_content(client, f"/s/opens{query}", **FRAME)
        assert f'src="{ORIGIN}/p/opens{passed}"' in framed.text, query
        await _on_content(client, f"/p/opens{query}", **FRAME)
        assert pages.modes[-1] == mode, query
    for name, value in policy.shell_headers(ORIGIN, CONSOLE).items():
        assert shell.headers[name] == value, name
    page = await _on_content(client, "/p/opens", **FRAME)
    assert (page.status_code, page.content) == (200, b"<!doctype html><p>hello</p>")
    assert page.headers["content-type"] == "text/html; charset=utf-8"
    for name, value in policy.page_headers(ORIGIN, CONSOLE).items():
        assert page.headers[name] == value, name


# ───────────────────────── the headers, as ADR 0301 writes them ─────────────────────────


def test_the_shells_policy_is_the_records() -> None:
    assert policy.shell_headers(ORIGIN, CONSOLE)["Content-Security-Policy"] == (
        "default-src 'none'; style-src 'unsafe-inline'; frame-src https://pages.example.net; "
        "frame-ancestors https://app.example.com"
    )


def test_the_pages_policy_is_the_records() -> None:
    assert policy.page_headers(ORIGIN, CONSOLE)["Content-Security-Policy"] == (
        "sandbox allow-scripts; default-src 'none'; "
        "script-src 'unsafe-inline' https://pages.example.net/libs/; style-src 'unsafe-inline'; "
        "img-src data: blob:; media-src data: blob:; font-src data: https://pages.example.net/libs/; "
        "connect-src 'none'; form-action 'none'; "
        "base-uri 'none'; frame-src 'none'; worker-src 'none'; object-src 'none'; webrtc 'block'; "
        # A browser checks every ancestor of the frame: the shell, then the console that holds the shell.
        "frame-ancestors https://pages.example.net https://app.example.com"
    )


def test_a_reports_policy_runs_its_renderer_and_nothing_else() -> None:
    """ADR 0309 §3: no `'unsafe-inline'`, one file of `/libs/` (a path without a final `/` names that file
    alone), no image, and no HTML sink a browser that enforces Trusted Types would let a script use."""
    assert policy.report_headers(ORIGIN, CONSOLE, "report-1.0.0.js")["Content-Security-Policy"] == (
        "sandbox allow-scripts; default-src 'none'; "
        "script-src https://pages.example.net/libs/report-1.0.0.js; style-src 'unsafe-inline'; "
        "img-src 'none'; media-src 'none'; font-src https://pages.example.net/libs/; "
        "connect-src 'none'; form-action 'none'; "
        "base-uri 'none'; frame-src 'none'; worker-src 'none'; object-src 'none'; webrtc 'block'; "
        "require-trusted-types-for 'script'; trusted-types 'none'; "
        "frame-ancestors https://pages.example.net https://app.example.com"
    )
    for hostile in ("report-1.0.0.js; script-src *", "../x.js", "report.js 'unsafe-inline'", "/libs/x.js"):
        with pytest.raises(ValueError, match="script's file"):
            policy.report_headers(ORIGIN, CONSOLE, hostile)


def test_an_inert_pages_policy_runs_no_script_at_all() -> None:
    """ADR 0338 §5: a page refused only for its sources is shown without a script, its own or one of `/libs/`:
    no `allow-scripts`, `script-src 'none'`, nothing fetched but `data:` and the kit's fonts, no
    connection."""
    assert policy.inert_headers(ORIGIN, CONSOLE)["Content-Security-Policy"] == (
        "sandbox; default-src 'none'; script-src 'none'; style-src 'unsafe-inline'; img-src data:; "
        "font-src data: https://pages.example.net/libs/; form-action 'none'; base-uri 'none'; "
        "frame-ancestors https://pages.example.net https://app.example.com"
    )
    directives = policy.inert_headers(ORIGIN, CONSOLE)["Content-Security-Policy"].split("; ")
    assert "allow-scripts" not in directives[0] and not any(d.startswith("connect-src") for d in directives)
    with pytest.raises(ValueError, match="is not an origin"):
        policy.inert_headers("https://a.example; script-src *", CONSOLE)


def test_the_shell_of_an_inert_page_frames_it_without_scripts() -> None:
    shell = policy.shell_document(ORIGIN, TOKEN, "dark", inert=True).decode()
    assert "<script" not in shell and "allow-scripts" not in shell
    assert f'src="{ORIGIN}/p/{TOKEN}?mode=dark" sandbox="" ' in shell


async def test_an_inert_page_is_served_under_the_inert_policy(
    with_pages: tuple[AsyncClient, Pages],
) -> None:
    """What the resolver says of the page decides the shell's frame and the page's policy, at each request."""
    client, pages = with_pages
    pages.inert = True
    shell = await _on_content(client, "/s/opens", **FRAME)
    assert shell.status_code == 200 and 'sandbox=""' in shell.text and "allow-scripts" not in shell.text
    for name, value in policy.shell_headers(ORIGIN, CONSOLE).items():
        assert shell.headers[name] == value, name
    page = await _on_content(client, "/p/opens", **FRAME)
    assert (page.status_code, page.content) == (200, b"<!doctype html><p>hello</p>")
    for name, value in policy.inert_headers(ORIGIN, CONSOLE).items():
        assert page.headers[name] == value, name
    pages.inert = False
    page = await _on_content(client, "/p/opens", **FRAME)
    running = policy.page_headers(ORIGIN, CONSOLE)["Content-Security-Policy"]
    assert page.headers["content-security-policy"] == running


@pytest.mark.parametrize(
    "headers",
    [
        policy.shell_headers(ORIGIN, CONSOLE),
        policy.page_headers(ORIGIN, CONSOLE),
        policy.refusal_headers(ORIGIN, CONSOLE),
        policy.report_headers(ORIGIN, CONSOLE, "report-1.0.0.js"),
        policy.inert_headers(ORIGIN, CONSOLE),
    ],
    ids=["shell", "page", "refusal", "report", "inert"],
)
def test_what_every_framed_answer_carries(headers: dict[str, str]) -> None:
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Cache-Control"] == "no-store"
    assert headers["Vary"] == "Sec-Fetch-Dest"
    assert headers["X-DNS-Prefetch-Control"] == "off"
    denied = headers["Permissions-Policy"].split(", ")
    assert {"camera=()", "microphone=()", "geolocation=()", "clipboard-read=()", "usb=()"} <= set(denied)
    assert all(entry.endswith("=()") for entry in denied)
    assert "access-control-allow-origin" not in {name.lower() for name in headers}


def test_the_shell_gives_the_page_nothing() -> None:
    shell = policy.shell_document(ORIGIN, TOKEN).decode()
    assert "<script" not in shell
    assert 'sandbox="allow-scripts"' in shell, "nothing beside it: no origin, form, pop-up or download"
    assert 'referrerpolicy="no-referrer"' in shell
    # The element denies what the response denies.
    allow = shell.partition('allow="')[2].partition('"')[0].replace("&#x27;", "'").split("; ")
    assert allow == [f"{feature} 'none'" for feature in policy.DENIED_FEATURES]
    assert len(allow) == len(policy.PERMISSIONS_POLICY.split(", ")) > 30


@pytest.mark.parametrize(
    "origin", ["https://a.example; script-src *", "*", "https://a.example/x", "'self'", ""]
)
def test_a_policy_is_never_written_with_something_else_than_an_origin(origin: str) -> None:
    with pytest.raises(ValueError, match="is not an origin"):
        policy.shell_headers(ORIGIN, origin)
    with pytest.raises(ValueError, match="is not an origin"):
        policy.page_headers(origin, CONSOLE)
    with pytest.raises(ValueError, match="is not an origin"):
        policy.page_headers(ORIGIN, origin)


# ───────────────────────── the libraries ─────────────────────────


async def test_a_listed_library_is_served_for_ever_to_an_opaque_origin(
    with_pages: tuple[AsyncClient, Pages],
) -> None:
    client, _ = with_pages
    answer = await _on_content(client, f"/libs/{MERMAID.file}", Origin="null")
    assert (answer.status_code, answer.content) == (200, MERMAID.content)
    assert answer.headers["content-type"] == "text/javascript; charset=utf-8"
    assert answer.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert answer.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in answer.headers
    assert answer.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "path",
    [
        "/libs/manifest.json",
        "/libs/../host.py",
        "/libs/%2e%2e/host.py",
        "/libs/..%2fhost.py",
        "/libs/..%5chost.py",
        "/libs/%2e%2e%2f%2e%2e%2fconfig.py",
        "/libs//etc/passwd",
        "/libs/%2fetc%2fpasswd",
        "/libs/.",
        "/libs/..",
        "/libs/mermaid-11.4.0.min.js/",
        "/libs/mermaid-11.4.0.min.js%00.js",
        "/libs/mermaid-11.4.0.min.js%0a",
        "/libs/MERMAID-11.4.0.min.js",
        "/libs/unlisted.js",
        "/libs/",
        "/libs",
    ],
)
async def test_a_name_that_is_not_in_the_list_is_a_404(app: Any, declared: None, path: str) -> None:
    """Sent as raw paths: a client library would resolve the dots before the server saw them."""
    from urllib.parse import unquote

    host = ContentHost(app, pages=Pages(), library={MERMAID.file: MERMAID})
    for spelled in {path, unquote(path)}:
        assert await _raw(host, [(b"host", CONTENT.encode())], spelled) == 404, spelled


def _shelf(directory: Path, **changed: Any) -> Path:
    content = b"export default 1;\n"
    (directory / "chart-4.4.0.min.js").write_bytes(content)
    entry = {
        "name": "chart",
        "version": "4.4.0",
        "file": "chart-4.4.0.min.js",
        "sha256": hashlib.sha256(content).hexdigest(),
        "licence": "MIT",
        **changed,
    }
    entry = {key: value for key, value in entry.items() if value is not None}
    (directory / "manifest.json").write_text(json.dumps({"libraries": [entry]}))
    return directory


def test_a_manifest_is_read_with_the_bytes_it_names(tmp_path: Path) -> None:
    (tmp_path / "unlisted.js").write_text("1")
    shelf = libraries.load(_shelf(tmp_path))
    assert list(shelf) == ["chart-4.4.0.min.js"]
    assert shelf["chart-4.4.0.min.js"].content == b"export default 1;\n"
    assert shelf["chart-4.4.0.min.js"].licence == "MIT"


@pytest.mark.parametrize(
    ("changed", "why"),
    [
        ({"sha256": "0" * 64}, "are not those of its sha256"),
        ({"licence": None}, "holds exactly"),
        ({"licence": " "}, "something in it"),
        ({"extra": "x"}, "holds exactly"),
        ({"file": "../chart-4.4.0.min.js"}, "not the name of a file it may list"),
        ({"file": "/etc/chart-4.4.0.js"}, "not the name of a file it may list"),
        ({"file": "chart-4.4.0.html"}, "not the name of a file it may list"),
        ({"file": "chart-4.4.0.css"}, "not the name of a file it may list"),
        ({"version": "4.5.0"}, "does not hold its version"),
        ({"file": "absent-4.4.0.js"}, "not a file beside the manifest"),
    ],
)
def test_a_manifest_that_does_not_hold_is_refused(tmp_path: Path, changed: dict[str, Any], why: str) -> None:
    with pytest.raises(LibraryError, match=why):
        libraries.load(_shelf(tmp_path, **changed))


def test_a_link_out_of_the_directory_is_refused(tmp_path: Path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_bytes(b"export default 1;\n")
    shelf = tmp_path / "libs"
    shelf.mkdir()
    _shelf(shelf)
    (shelf / "chart-4.4.0.min.js").unlink()
    (shelf / "chart-4.4.0.min.js").symlink_to(outside)
    with pytest.raises(LibraryError, match="not a file beside the manifest"):
        libraries.load(shelf)


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"libraries": {}}', '{"libraries": ["x"]}'])
def test_a_manifest_that_is_not_one_is_refused(tmp_path: Path, text: str) -> None:
    (tmp_path / "manifest.json").write_text(text)
    with pytest.raises(LibraryError):
        libraries.load(tmp_path)


def test_the_shipped_list_holds_and_lists_every_file_beside_it() -> None:
    shipped = {**libraries.load(), **libraries.stylesheets()}
    beside = {path.name for path in libraries.LIBRARIES.iterdir()} - {libraries.MANIFEST}
    texts = {re.sub(r"(\.min)?\.(m?js|woff2|css)$", ".LICENSE.txt", file) for file in shipped}
    assert beside == set(shipped) | texts, "a library, or the text of its licence, is missing or not listed"


def test_the_scripts_run_under_a_policy_without_eval() -> None:
    """`new Function` and `eval` are refused by the page's policy. Mermaid holds one form of the first,
    `Function("return this")()`, which Lodash calls only where neither `globalThis` nor `self` exists."""
    shipped = {
        library.name: library.content.decode() for library in libraries.load().values() if library.is_script
    }
    assert set(shipped) == {
        "chart.js",
        "@mermaid-js/tiny",
        libraries.KIT,
        libraries.REPORT,
        libraries.RECORDS,
        libraries.INTERFACE,
        libraries.APP,
    }
    for name, text in shipped.items():
        called = text.replace('||Function("return this")()', "")
        assert not re.search(r"\beval\(|\bFunction\(", called), name
        assert "importScripts" not in text, name
    assert "org.eclipse.elk" not in shipped["@mermaid-js/tiny"], "the layout engine under the Eclipse licence"


# ───────────────────────── the kit (S97-03, ADR 0309 §4) ─────────────────────────

#: Every kit ever served, and its digest: a page names its kit by file and is opened for years, so a kit is
#: never rewritten nor removed. A new kit adds a line here; none is taken away.
SERVED_KITS = {"kit-1.0.0.js": "57f056867e2f50a22a22efdac6dc0f372d4c96140e0ce52fc1cc5684b270053d"}


def test_a_kit_once_served_is_served_with_the_same_bytes() -> None:
    shipped = libraries.load()
    for file, digest in SERVED_KITS.items():
        assert file in shipped, f"{file} was served: pages name it"
        assert (shipped[file].name, shipped[file].sha256) == (libraries.KIT, digest)
        assert hashlib.sha256(shipped[file].content).hexdigest() == digest
    kits = [file for file, library in shipped.items() if library.name == libraries.KIT]
    assert set(kits) == set(SERVED_KITS), "a new kit is added to SERVED_KITS"


#: Every renderer of a report ever served, and its digest (S97-06, ADR 0309 §3): browsers keep a file of
#: `/libs/` for a year, and the security review is of these bytes. A new renderer adds a line here; none is
#: taken away.
SERVED_RENDERERS = {"report-1.0.0.js": "2a335797403f2966fce86a63fe5c0e233ea54dc60345f4d2f3e21d02b10366ad"}
#: What the renderer never calls: it writes a report's texts as text, and runs nothing it is given.
_SINKS = re.compile(
    r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|DOMParser|createContextualFragment|srcdoc"
    r"|\beval\(|\bFunction\(|setTimeout|setInterval|importScripts|fetch\(|XMLHttpRequest|WebSocket"
    r"|EventSource|sendBeacon|localStorage|sessionStorage|indexedDB|\.href\b|\.src\b|location"
)


def test_a_renderer_once_served_is_served_with_the_same_bytes_and_calls_no_sink() -> None:
    shipped = libraries.load()
    for file, digest in SERVED_RENDERERS.items():
        assert file in shipped, f"{file} was served: browsers keep it"
        assert (shipped[file].name, shipped[file].sha256) == (libraries.REPORT, digest)
        assert hashlib.sha256(shipped[file].content).hexdigest() == digest
        assert not _SINKS.findall(shipped[file].content.decode()), file
    renderers = [file for file, library in shipped.items() if library.name == libraries.REPORT]
    assert set(renderers) == set(SERVED_RENDERERS), "a new renderer is added to SERVED_RENDERERS"


#: The records library a page names (S97-09d, ADR 0314 §4): versioned as the kit is, never rewritten once
#: served.
SERVED_RECORDS = {"records-1.0.0.js": "ea460a31ff8f774bbdaca1bb6b4d721e27e58337fa523212733d07bd6f8e4acf"}


def test_a_records_library_once_served_is_served_with_the_same_bytes() -> None:
    shipped = libraries.load()
    for file, digest in SERVED_RECORDS.items():
        assert file in shipped, f"{file} was served: pages name it"
        assert (shipped[file].name, shipped[file].sha256) == (libraries.RECORDS, digest)
        assert hashlib.sha256(shipped[file].content).hexdigest() == digest
        assert shipped[file].is_script and shipped[file].licence == "Apache-2.0"
    served = [file for file, library in shipped.items() if library.name == libraries.RECORDS]
    assert set(served) == set(SERVED_RECORDS), "a new records library is added to SERVED_RECORDS"


#: The relay of a server's own interface (ADR 0353), the one script of the shell that holds it: versioned as
#: the renderer is.
SERVED_RELAYS = {"interface-1.0.0.js": "92ebf0efa4ea09708aaf54eb055a641b439023f44d0294665da89fc1ef6b3d10"}


def test_an_interfaces_relay_once_served_is_served_with_the_same_bytes_and_calls_no_sink() -> None:
    shipped = libraries.load()
    for file, digest in SERVED_RELAYS.items():
        assert (shipped[file].name, shipped[file].sha256) == (libraries.INTERFACE, digest)
        assert hashlib.sha256(shipped[file].content).hexdigest() == digest
        assert not _SINKS.findall(shipped[file].content.decode()), file
    relays = [file for file, library in shipped.items() if library.name == libraries.INTERFACE]
    assert set(relays) == set(SERVED_RELAYS), "a new relay is added to SERVED_RELAYS"
    assert libraries.relay_of(shipped) in SERVED_RELAYS


#: What a partner's own page of an app asks its shell with (ADR 0391): versioned as the Kit is.
SERVED_APPS = {"app-1.0.0.js": "cfddbc4fb348a7eb2b9f193fc80ad02ca09d4dcaec5d3b46e152fddd94be236f"}


def test_an_apps_library_once_served_is_served_with_the_same_bytes_and_calls_no_sink() -> None:
    shipped = libraries.load()
    for file, digest in SERVED_APPS.items():
        assert (shipped[file].name, shipped[file].sha256) == (libraries.APP, digest)
        assert hashlib.sha256(shipped[file].content).hexdigest() == digest
        # It stops waiting for a shell that does not answer: its one timer, and nothing else of the list.
        assert _SINKS.findall(shipped[file].content.decode()) == ["setTimeout"], file
    served = [file for file, library in shipped.items() if library.name == libraries.APP]
    assert set(served) == set(SERVED_APPS), "a new library of apps is added to SERVED_APPS"


async def test_a_font_of_the_kit_is_served_as_a_font_to_an_opaque_origin(app: Any, declared: None) -> None:
    """A page's browser asks for a font in CORS mode, from an opaque origin: without `*`, no font."""
    host = ContentHost(app, pages=Pages())
    (font,) = [file for file in libraries.load() if file.startswith("geist-latin-wght-")]
    async with AsyncClient(transport=ASGITransport(app=host), base_url="http://test") as http:
        answer = await _on_content(http, f"/libs/{font}", Origin="null")
        stylesheet = await _on_content(http, f"/libs/{next(iter(libraries.stylesheets()))}")
    assert (answer.status_code, answer.content[:4]) == (200, b"wOF2")
    assert answer.headers["content-type"] == "font/woff2"
    assert answer.headers["access-control-allow-origin"] == "*"
    assert answer.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert stylesheet.status_code == 404, "the stylesheet is written in a page, never served"


def test_a_stylesheet_is_listed_apart_and_one_that_closes_its_element_is_refused(tmp_path: Path) -> None:
    _shelf(tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    sheet = b":root{--g-primary:#123456}"
    (tmp_path / "look-1.0.css").write_bytes(sheet)
    entry = {"name": "look", "version": "1.0", "file": "look-1.0.css", "licence": "MIT"}
    manifest["stylesheets"] = [{**entry, "sha256": hashlib.sha256(sheet).hexdigest()}]
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    assert list(libraries.load(tmp_path)) == ["chart-4.4.0.min.js"]
    assert libraries.stylesheets(tmp_path)["look-1.0.css"].content == sheet
    hostile = b"a{}</style><script>alert(1)</script>"
    (tmp_path / "look-1.0.css").write_bytes(hostile)
    manifest["stylesheets"] = [{**entry, "sha256": hashlib.sha256(hostile).hexdigest()}]
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(LibraryError, match="would end the element"):
        libraries.stylesheets(tmp_path)
    manifest["stylesheets"] = [{**entry, "file": "look-1.0.js", "sha256": "0" * 64}]
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(LibraryError, match="not the name of a file it may list"):
        libraries.stylesheets(tmp_path)


# ───────────────────────── what the console and the operator are told ─────────────────────────


async def test_the_edition_says_whether_pages_run_and_why_not(client: AsyncClient, declared: None) -> None:
    assert (await client.get("/api/v1/edition")).json()["pages"] == {"available": True, "reason": None}


async def test_without_an_origin_the_edition_says_what_is_missing(client: AsyncClient) -> None:
    said = (await client.get("/api/v1/edition")).json()["pages"]
    assert said == {"available": False, "reason": "no_content_origin"}


def test_the_start_up_says_it_too(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api import main

    said: list[str] = []
    monkeypatch.setattr(main, "announce_the_content_origin", lambda settings: said.append("announced"))
    with TestClient(app):
        pass
    assert said == ["announced"]


def test_what_the_start_up_says(declared: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import Settings
    from tranibor_api.content.host import announce

    with structlog.testing.capture_logs() as logs:
        announce(Settings())
        monkeypatch.setenv("TRANIBOR_CONTENT_ORIGIN", "")
        announce(Settings())
    assert [entry["event"] for entry in logs] == ["content_origin.declared", "content_origin.none"]
    assert "global.contentOrigin" in logs[1]["detail"]


def test_a_route_of_the_api_is_still_read_by_this_test(app: Any) -> None:
    """`_every_route` would be empty, and its test vacuous, if the application held no route of FastAPI's."""
    assert any(isinstance(c.route, APIRoute) for c in iter_route_contexts(app.routes))
