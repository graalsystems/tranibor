# SPDX-License-Identifier: Apache-2.0
"""A page carries the organisation's title font (S102-15, ADR 0309 §4).

The theme's title font (`fonts.title`) reaches a page as the console wears it: one `@font-face` per face,
served by the content host under `/libs/theme/<org>/<sha256>.woff2`, which the page's policy already allows,
and `--g-font-title` / `--g-font-title-weight`, which the design system's stylesheet gives the titles. The
content host serves only a face the organisation's theme declares, read through the API's own route, a woff2
file of at most `theme_fonts.MAX_BYTES`. A theme without a title font changes nothing."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI, Response
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_api.content import headers, look, theme_fonts
from tranibor_api.extensions import declare_theme_provider, reset
from tranibor_api.theme import DEFAULT_THEME

from .kits.artifact_pages import CONTENT, OWNER, PAGE, Enter, a_page, another_browser, ask, opened, token_of
from .theme_fixtures import sample

#: Where the sample theme says its title face is.
FACE_PATH = "/api/v1/theme-assets/sample-serif.woff2"
#: A file with a woff2 signature: what the browser makes of it is not the point.
FONT = theme_fonts.WOFF2 + b"\x00\x01\x00\x00" + b"face" * 64
OTHER_FONT = theme_fonts.WOFF2 + b"\x00\x01\x00\x00" + b"other" * 64


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture(autouse=True)
def _clean_seams() -> Iterator[None]:
    reset()
    yield
    reset()


def _files(app: FastAPI, files: dict[str, bytes]) -> None:
    """The API serves these files publicly, as an extension serves a theme's (`/api/v1/theme/assets/…`)."""
    for path, data in files.items():

        async def file(data: bytes = data) -> Response:
            return Response(data, media_type="font/woff2")

        app.router.add_api_route(path, file, methods=["GET"])


def _provider(theme: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every organisation's theme is `served["theme"]`, which a test may change."""
    served = {"theme": theme}
    declare_theme_provider(lambda session, org: served["theme"])
    return served


async def _face(client: AsyncClient, path: str, method: str = "GET") -> Any:
    """What the content host answers a page's browser asking for a font: no cookie, no frame."""
    async with another_browser(client) as nobody:
        return await nobody.request(method, path, headers={"Host": CONTENT})


def _face_rule(url: str) -> str:
    return (
        f'@font-face{{font-family:"Sample Serif";src:url("{url}") format("woff2");'
        "font-weight:300;font-style:normal;font-display:swap}"
    )


TITLE = ':root{--g-font-title:"Sample Serif",var(--g-font-sans);--g-font-title-weight:300;}'


@pytest.mark.usefixtures("content_host")
async def test_a_page_carries_the_title_font_served_where_its_policy_allows(
    app: FastAPI, client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    _files(app, {FACE_PATH: FONT})
    _provider(sample())
    owner = await people(OWNER)
    token = token_of(await ask(owner, await a_page(page_store)))
    page = await opened(client, f"{token}?mode=light")
    assert page.status_code == 200
    url = f"/libs/theme/northwind/{_sha(FONT)}.woff2"
    assert _face_rule(url) in page.text
    assert TITLE in page.text
    # After the kit's own default (`--g-font-title: var(--g-font-sans)`), so it wins; before the colours.
    assert page.text.index(TITLE) > page.text.index("--g-font-title: var(--g-font-sans)")
    # The face's address is the content host's `/libs/`, the one place the page's policy loads a font from.
    policy = page.headers["content-security-policy"]
    assert f"font-src data: https://{CONTENT}/libs/;" in policy
    assert url.startswith("/libs/")
    face = await _face(client, url)
    assert (face.status_code, face.content) == (200, FONT)
    assert face.headers["content-type"] == "font/woff2"
    assert face.headers["access-control-allow-origin"] == "*", "a font is fetched in CORS mode"
    assert "immutable" in face.headers["cache-control"], "its name holds its digest"
    head = await _face(client, url, "HEAD")
    assert (head.status_code, head.content, head.headers["content-length"]) == (200, b"", str(len(FONT)))
    assert (await _face(client, url, "POST")).status_code == 405


def test_a_report_page_s_policy_loads_the_face_from_the_same_place() -> None:
    """A report's page is dressed by the same `served`: its stricter policy still names `/libs/`."""
    policy = headers.report_headers(f"https://{CONTENT}", "http://localhost:3000", "report-1.0.0.js")
    assert f"font-src https://{CONTENT}/libs/;" in policy["Content-Security-Policy"]


@pytest.mark.usefixtures("content_host")
async def test_a_face_the_theme_does_not_declare_is_never_served(
    app: FastAPI, client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    undeclared = "/api/v1/theme-assets/other.woff2"
    _files(app, {FACE_PATH: FONT, undeclared: OTHER_FONT})
    served = _provider(sample())
    owner = await people(OWNER)
    await opened(client, token_of(await ask(owner, await a_page(page_store))))
    # A file the API serves, but no face of the theme: its digest opens nothing.
    assert (await _face(client, f"/libs/theme/northwind/{_sha(OTHER_FONT)}.woff2")).status_code == 404
    # The declared face, under another organisation whose theme does not declare it (the provider gives the
    # same theme to every organisation here, so the instance's theme is asked of a provider-less platform).
    reset()
    assert (await _face(client, f"/libs/theme/_/{_sha(FONT)}.woff2")).status_code == 404
    served = _provider(sample())
    assert (await _face(client, f"/libs/theme/northwind/{_sha(FONT)}.woff2")).status_code == 200
    # The theme changed: the face it no longer declares is no longer served.
    served["theme"] = {**sample(), "fonts": {}}
    assert (await _face(client, f"/libs/theme/northwind/{_sha(FONT)}.woff2")).status_code == 404
    for odd in ("/libs/theme/northwind/abc.woff2", f"/libs/theme/North/{_sha(FONT)}.woff2", "/libs/theme/"):
        assert (await _face(client, odd)).status_code == 404, odd


@pytest.mark.usefixtures("content_host")
@pytest.mark.parametrize(
    "data",
    [
        theme_fonts.WOFF2 + b"\x00" * theme_fonts.MAX_BYTES,  # one byte too many
        b"<svg xmlns='http://www.w3.org/2000/svg'/>",  # not a woff2 file
        b"wOFF" + b"\x00" * 64,  # a woff 1 file: the theme's schema allows woff2 only
    ],
    ids=["too-large", "not-a-font", "woff1"],
)
async def test_a_file_too_large_or_not_woff2_is_no_face(
    app: FastAPI, client: AsyncClient, people: Enter, page_store: FakeObjectStore, data: bytes
) -> None:
    _files(app, {FACE_PATH: data})
    _provider(sample())
    owner = await people(OWNER)
    page = await opened(client, token_of(await ask(owner, await a_page(page_store))))
    assert page.status_code == 200
    assert "/libs/theme/" not in page.text and '@font-face{font-family:"Sample Serif"' not in page.text
    assert TITLE in page.text, "the family is still named: a browser that holds it uses it"
    assert (await _face(client, f"/libs/theme/northwind/{_sha(data)}.woff2")).status_code == 404


async def test_the_reader_keeps_no_body_over_the_cap() -> None:
    """The API's answer is read through the application itself, and a body over the cap is not kept."""
    api = FastAPI()
    _files(api, {"/api/v1/big.woff2": b"x" * (theme_fonts.MAX_BYTES + 1), "/api/v1/ok.woff2": FONT})
    read = theme_fonts.api_reader(api, "http://localhost:8000")
    assert await read("/api/v1/ok.woff2") == FONT
    assert await read("/api/v1/big.woff2") is None
    assert await read("/api/v1/missing.woff2") is None


@pytest.mark.usefixtures("content_host")
async def test_a_theme_without_a_title_font_changes_nothing(
    app: FastAPI, client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    without = {key: value for key, value in sample().items() if key != "fonts"}
    _files(app, {FACE_PATH: FONT})
    _provider(without)
    owner = await people(OWNER)
    page = await opened(client, token_of(await ask(owner, await a_page(page_store))) + "?mode=light")
    assert page.content == look.dressed(PAGE, look.style(without, "light"))
    assert '--g-font-title:"' not in page.text and "/libs/theme/" not in page.text
    assert '--g-font-title:"' not in look.style(DEFAULT_THEME, None).decode()
    # The same theme with its title font differs by exactly the font's variables.
    assert look.style(sample(), "light").decode() == look.style(without, "light").decode().replace(
        ":root{color-scheme:light;", TITLE + ":root{color-scheme:light;", 1
    )


@pytest.mark.parametrize(
    "font",
    [
        {"family": 'X";}body{color:hotpink', "weight": 300},
        {"family": "Sample Serif", "weight": 950},
        {"family": "Sample Serif", "weight": True},
        {"faces": [{"src": "https://fonts.example.com/a.woff2", "weight": 300, "style": "normal"}]},
        {"faces": [{"src": "/api/v1/internal/a.woff2", "weight": 300, "style": "normal"}]},
        {"faces": [{"src": "/api/v1/theme/../me.woff2", "weight": 300, "style": "normal"}]},
        {"faces": [{"src": "/api/v1/a.woff", "weight": 300, "style": "normal"}]},
        {"faces": [{"src": "/api/v1/a.woff2", "weight": 300, "style": "oblique"}]},
        {"faces": [{"src": f"/api/v1/f{n}.woff2", "weight": 300, "style": "normal"} for n in range(9)]},
    ],
    ids=["family", "weight", "bool-weight", "foreign", "internal", "dotdot", "woff1", "style", "nine-faces"],
)
def test_a_title_font_with_anything_wrong_is_dropped_whole(font: dict[str, Any]) -> None:
    theme = sample()
    theme["fonts"]["title"].update(font)
    assert theme_fonts.title_font(theme) is None
    said = look.style(theme, "light").decode()
    assert '--g-font-title:"' not in said and "hotpink" not in said


def test_a_face_address_that_is_not_the_content_host_s_is_not_written() -> None:
    """`look` writes only an address of `/libs/theme/`, whatever it is handed."""
    hostile = [theme_fonts.ServedFace("https://fonts.example.com/a.woff2", 300, "normal")]
    said = look.style(sample(), "light", hostile).decode()
    assert "fonts.example.com" not in said and TITLE in said
    served = [theme_fonts.ServedFace(f"/libs/theme/_/{_sha(FONT)}.woff2", 300, "italic")]
    assert f'src:url("/libs/theme/_/{_sha(FONT)}.woff2")' in look.style(sample(), "light", served).decode()
