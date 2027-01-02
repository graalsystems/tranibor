# SPDX-License-Identifier: Apache-2.0
"""`tranibor app preview` shows a partner's own page (S112-48): served from a second port under the
platform's own policy, with the platform's libraries, and what the browser refuses said in the terminal."""

from __future__ import annotations

import asyncio
import json
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
import yaml
from tranibor_cli.app_server import Preview, Server
from tranibor_cli.app_world import load
from tranibor_core.page_policy import PageScripts, page_style, with_style
from tranibor_core.plugins.apps import read_page

FIXTURE = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "field-desk"
PAGE = "apps/field-desk/new-quote.html"
BASE = "/api/v1/me/apps/preview/field-desk"
FRAME = {"Sec-Fetch-Dest": "iframe"}


@pytest.fixture
def plugin(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "field-desk"))


@pytest.fixture
def said() -> list[str]:
    return []


def _serve(plugin: Path, said: list[str], *, width: int | None = None) -> Iterator[Server]:
    running = Server(Preview(plugin, lambda: load(plugin), said.append), width=width)
    thread = threading.Thread(target=running.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield running
    running.shutdown()
    running.server_close()


@pytest.fixture
def server(plugin: Path, said: list[str]) -> Iterator[Server]:
    yield from _serve(plugin, said)


def opened(server: Server, screen: str = "new-quote") -> httpx.Response:
    """What the app asks when a screen with its own page is drawn."""
    return httpx.post(f"{server.url}{BASE.lstrip('/')}/screens/{screen}/page")


def address(server: Server) -> tuple[str, str]:
    """The content origin and the token of a freshly opened page."""
    answer = opened(server)
    assert answer.status_code == 200, answer.text
    url = urlsplit(answer.json()["url"])
    return f"{url.scheme}://{url.netloc}", url.path.removeprefix("/s/")


# -- the platform's own policy ----------------------------------------------------------------------------


def _from_the_api(
    origin: str, console: str, token: str, part: str, document: bytes, scripts: PageScripts
) -> httpx.Response:
    """The same page through the content host of the API, under the same two origins."""
    from tranibor_api.content.host import ContentHost, ContentPage

    async def pages(_: str) -> ContentPage:
        async def read(mode: object) -> bytes:
            return document

        return ContentPage(console_origin=console, document=read, app=scripts)

    async def ask() -> httpx.Response:
        host = ContentHost(app=None, pages=pages)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=host), base_url=origin) as client:
            return await client.get(f"/{part}/{token}", headers=FRAME)

    return asyncio.run(ask())


def test_the_preview_serves_the_policy_of_the_platform(
    server: Server, plugin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.content import look
    from tranibor_api.content.libraries import load as served
    from tranibor_api.theme import MODES, effective_tokens

    origin, token = address(server)
    console = server.url.rstrip("/")
    assert origin != console
    scripts = read_page(plugin, PAGE)
    files = {library.name: file for file, library in reversed(list(served().items()))}
    document = with_style(
        (plugin / PAGE).read_bytes(),
        page_style(
            {mode: effective_tokens({}, mode) for mode in MODES},
            None,
            accent=yaml.safe_load((plugin / "examples/apps/field-desk.yaml").read_text())["colour"],
            fonts={family: files[name] for family, name in look.FONTS},
        ),
    )
    monkeypatch.setenv("TRANIBOR_CONTENT_ORIGIN", origin)
    reset_settings_cache()
    try:
        for part in ("s", "p"):
            mine = httpx.get(f"{origin}/{part}/{token}", headers=FRAME)
            theirs = _from_the_api(
                origin,
                console,
                token,
                part,
                document,
                PageScripts(digests=scripts.inline_scripts, libraries=scripts.libraries),
            )
            assert mine.status_code == theirs.status_code == 200
            for name, value in theirs.headers.items():
                assert mine.headers[name] == value, (part, name)
            assert mine.content == theirs.content, part
    finally:
        monkeypatch.undo()
        reset_settings_cache()


def test_the_libraries_are_the_platforms_and_no_other_file_is_served(server: Server) -> None:
    from tranibor_api.content.headers import library_headers
    from tranibor_api.content.libraries import load as served

    origin, _ = address(server)
    for file, library in served().items():
        answer = httpx.get(f"{origin}/libs/{file}")
        assert (answer.status_code, answer.content) == (200, library.content), file
        assert answer.headers["content-type"] == library.media_type
        for name, value in library_headers().items():
            assert answer.headers[name] == value, (file, name)
    for path in (
        "/libs/manifest.json",
        "/libs/app-1.0.0.LICENSE.txt",
        "/libs/../theme.json",
        "/libs/%2e%2e%2ftheme.json",
        "/theme.json",
        "/_preview/state",
        f"{BASE}",
    ):
        assert httpx.get(f"{origin}{path}").status_code == 404, path


def test_a_page_is_given_to_a_frame_of_this_host_only(server: Server) -> None:
    origin, token = address(server)
    for path in (f"/s/{token}", f"/p/{token}"):
        assert httpx.get(origin + path).status_code == 404
        assert httpx.get(origin + path, headers={**FRAME, "Host": "evil.example"}).status_code == 403
    assert httpx.get(f"{origin}/p/unknown", headers=FRAME).status_code == 404
    # the app's own pages may frame the content origin, and no other
    policy = httpx.get(f"{server.url}a/preview/field-desk/s").headers["content-security-policy"]
    assert f"frame-src 'self' blob: {origin};" in policy


def test_a_screen_without_a_page_of_its_own_and_an_unknown_screen(server: Server) -> None:
    assert opened(server, "reminders").status_code == 409
    assert opened(server, "nothing").status_code == 404


def test_a_page_that_names_an_unserved_library_is_not_opened_and_says_so(
    server: Server, plugin: Path, said: list[str]
) -> None:
    (plugin / PAGE).write_text('<!doctype html><script src="/libs/jquery-1.js"></script>', "utf-8")
    answer = opened(server)
    assert (answer.status_code, answer.json()["code"]) == (409, "pages_off")
    assert any("/libs/jquery-1.js" in line for line in said), said


def test_a_page_without_the_app_library_is_told_that_the_blocks_will_replace_it(
    server: Server, plugin: Path, said: list[str]
) -> None:
    (plugin / PAGE).write_text("<!doctype html><p>Alone</p>", "utf-8")
    assert opened(server).json()["library"] == ""
    assert any("/libs/app-" in line and "blocks" in line for line in said), said


def test_at_a_given_width_the_blocks_are_drawn_and_the_terminal_says_why(
    plugin: Path, said: list[str]
) -> None:
    for server in _serve(plugin, said, width=390):
        assert opened(server).json()["code"] == "pages_off"
    assert any("--width" in line for line in said), said


# -- what the browser refuses -----------------------------------------------------------------------------


def _report(policy: str) -> str:
    """The address the report-only policy names."""
    return policy.split("report-uri ", 1)[1].split(",", 1)[0].split(";", 1)[0]


def _violation(blocked: str, directive: str = "connect-src", line: int = 12) -> bytes:
    said = {"blocked-uri": blocked, "effective-directive": directive, "line-number": line}
    return json.dumps({"csp-report": said}).encode()


def _send(url: str, body: bytes, kind: str = "application/csp-report", **headers: str) -> int:
    return httpx.post(url, content=body, headers={"Content-Type": kind, **headers}).status_code


def test_a_refusal_is_said_in_the_terminal(server: Server, said: list[str]) -> None:
    origin, token = address(server)
    shell, page = (httpx.get(f"{origin}/{part}/{token}", headers=FRAME) for part in ("s", "p"))
    for answer in (shell, page):
        enforced = answer.headers["content-security-policy"]
        watched = answer.headers["content-security-policy-report-only"]
        # The same rules, but those a report-only policy ignores, each with the address to report to.
        rules = enforced.split(", ")
        for rule in rules:
            kept = [d for d in rule.split("; ") if not d.startswith(("sandbox", "frame-ancestors"))]
            assert "; ".join(kept) in watched
        assert watched.count("report-uri ") == len(rules)
    url = _report(page.headers["content-security-policy-report-only"])
    assert url.startswith(origin + "/")
    said.clear()

    assert _send(url, _violation("https://example.com/x"), Origin="null") == 204
    assert len(said) == 1
    assert "connect-src" in said[0] and "https://example.com/x" in said[0] and "line 12" in said[0]
    assert "no server" in said[0] and PAGE in said[0]
    # once each
    assert _send(url, _violation("https://example.com/x")) == 204
    assert len(said) == 1
    # a script whose digest does not match
    assert _send(url, _violation("inline", "script-src-elem")) == 204
    assert "script-src-elem" in said[-1] and "digest" in said[-1]
    # The words are the page's own: nothing of them drives the terminal.
    assert _send(url, _violation("https://a.example/\x1b[2J\r\nfake ✓ line\u202e" + "a" * 900)) == 204
    assert said[-1].isprintable() and len(said[-1]) < 500, repr(said[-1])


def test_only_a_report_of_an_open_page_is_said(server: Server, said: list[str]) -> None:
    origin, token = address(server)
    page = httpx.get(f"{origin}/p/{token}", headers=FRAME)
    url = _report(page.headers["content-security-policy-report-only"])
    said.clear()
    body = _violation("https://example.com/")
    # another site's form or plain `fetch` cannot set this type without a preflight nobody answers
    assert _send(url, body, "text/plain") == 415
    assert _send(url, body, Host="evil.example") == 403
    assert _send(url.replace(token, "unknown"), body) == 404
    assert _send(url, b"not json") == 400
    assert _send(url, b"x" * 70_000) == 413
    assert said == []


def test_a_page_that_floods_is_heard_a_little(server: Server, said: list[str]) -> None:
    origin, token = address(server)
    page = httpx.get(f"{origin}/p/{token}", headers=FRAME)
    url = _report(page.headers["content-security-policy-report-only"])
    said.clear()
    for number in range(60):
        _send(url, _violation(f"https://example.com/{number}"))
    assert len(said) == 31 and "not shown" in said[-1]
