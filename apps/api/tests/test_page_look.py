# SPDX-License-Identifier: Apache-2.0
"""A page and a diagram are shown in the organisation's colours (S95-19, ADR 0301), dressed by the design
system's kit (S97-03, ADR 0309 §4): its stylesheet, its fonts from `/libs/` and the theme as `--g-*`
variables, written in what is served, never in what is kept."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_api.content import libraries, look
from tranibor_api.extensions import declare_theme_provider, reset
from tranibor_api.theme import DEFAULT_THEME, effective_tokens

from .kits.artifact_pages import API, DIAGRAM, OWNER, PAGE, Enter, a_page, as_served, ask, opened, token_of
from .theme_fixtures import sample

LIGHT, DARK = effective_tokens(DEFAULT_THEME, "light"), effective_tokens(DEFAULT_THEME, "dark")


@pytest.fixture(autouse=True)
def _clean_seams() -> Iterator[None]:
    reset()
    yield
    reset()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (b"<!doctype html>", b"<html lang='en'><p>a</p>"),
        (b"\xef\xbb\xbf\n <!-- a page --> <!DOCTYPE HTML PUBLIC 'x'>", b"<p>a</p>"),
        (b"", b"<p>no doctype</p><!doctype html>"),
        (b"", b"<!doctype html"),
        (b"", b""),
    ],
)
def test_the_style_follows_the_doctype(before: bytes, after: bytes) -> None:
    """Before it, the browser would read the page in quirks mode."""
    assert look.dressed(before + after, b"[style]") == before + b"[style]" + after


@pytest.mark.parametrize("hostile", [b" " * 2**21, b"<!--" * 2**19, b"<?" * 2**20, b"<!-- -->" * 2**18])
def test_a_page_made_to_be_slow_to_read_is_not(hostile: bytes) -> None:
    started = time.monotonic()
    assert look.dressed(hostile, b"[style]").startswith(b"[style]")
    assert time.monotonic() - started < 2


def _theme_part(said: bytes) -> str:
    """What `style` writes after the kit's stylesheet and fonts: the theme's own."""
    return said.decode().removeprefix("<style>").removeprefix(look.kit_stylesheet())


def test_the_console_s_mode_decides_and_without_it_the_browser_does() -> None:
    light, dark = (
        _theme_part(look.style(DEFAULT_THEME, "light")),
        _theme_part(look.style(DEFAULT_THEME, "dark")),
    )
    assert len(LIGHT) == len(DARK) == 101
    for role in LIGHT:
        assert f"--g-{role}:{LIGHT[role]};" in light and f"--g-{role}:{DARK[role]};" in dark
    for role in look.ROLES:
        assert f"--theme-{role}:var(--g-{role});" in light and f"--theme-{role}:var(--g-{role});" in dark
    assert "color-scheme:light;" in light and "color-scheme:dark;" in dark
    assert "@media" not in light + dark
    both = _theme_part(look.style(DEFAULT_THEME, None))
    first, _, second = both.partition("@media (prefers-color-scheme:dark)")
    assert f"--g-primary:{LIGHT['primary']};" in first and f"--g-primary:{DARK['primary']};" in second
    assert [look.mode_of(asked) for asked in ("light", "dark", "Dark", "", None)] == [
        "light",
        "dark",
        *[None] * 3,
    ]


def test_only_colours_are_written(monkeypatch: pytest.MonkeyPatch) -> None:
    hostile = dict(LIGHT, primary="red}</style><script>alert(1)</script>", border="url(https://evil.example)")
    monkeypatch.setattr(look, "effective_tokens", lambda theme, mode: hostile)
    said = _theme_part(look.style(DEFAULT_THEME, "light"))
    assert "evil" not in said and "script" not in said
    assert "--g-primary:" not in said and "--theme-primary:" not in said
    assert "--g-background:" in said and "--theme-background:" in said


def test_the_kit_comes_first_then_the_fonts_from_libs_then_the_theme() -> None:
    """ADR 0309 §4: the stylesheet is written (a page's policy links none), Geist is served from `/libs/`, and
    the theme's variables come after the stylesheet's defaults, so they win."""
    (sheet,) = libraries.stylesheets().values()
    said = look.style(DEFAULT_THEME, "light").decode()
    assert said.startswith("<style>" + sheet.content.decode()) and said.endswith("</style>")
    assert said.count("</style>") == 1
    for family, name in look.FONTS:
        (file,) = [file for file, library in libraries.load().items() if library.name == name]
        face = f'@font-face{{font-family:"{family}";src:url("/libs/{file}") format("woff2");'
        assert face in said, family
        assert f'"{family}"' in sheet.content.decode(), "the family the stylesheet names"
    assert said.index("@font-face") > len(sheet.content.decode()) > 20_000
    assert said.index("--g-primary:#") > said.index("@font-face")


def test_a_theme_s_radii_are_written_within_their_bounds() -> None:
    said = _theme_part(look.style(sample(), "light"))
    assert ":root{--g-radius-control:2px;--g-radius-surface:4px;--g-radius-pill:0px;}" in said
    hostile = {**DEFAULT_THEME, "radius": {"control": 9, "surface": "4px;}body{x:y", "pill": True}}
    assert "--g-radius" not in _theme_part(look.style(hostile, "light"))


@pytest.mark.usefixtures("content_host")
@pytest.mark.parametrize("data", [PAGE, DIAGRAM])
async def test_a_page_is_served_in_the_organisation_s_colours_and_kept_without_them(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, data: bytes
) -> None:
    asked: list[str | None] = []

    def provider(session: Any, org: str | None) -> dict[str, Any]:
        asked.append(org)
        return sample()

    declare_theme_provider(provider)
    owner = await people(OWNER)
    kind = {"type_": "mermaid", "layout": "diagram"} if data == DIAGRAM else {}
    head = await a_page(page_store, data=data, **kind)
    token = token_of(await ask(owner, head))
    shell = await opened(client, token, "s")
    assert asked == [], "the shell has no colour: its frame is the page's"
    assert "--theme-" not in shell.text
    for mode in ("light", "dark"):
        served = await opened(client, f"{token}?mode={mode}")
        assert served.status_code == 200
        ours = effective_tokens(sample(), mode)
        assert ours["primary"] != effective_tokens(DEFAULT_THEME, mode)["primary"], "the sample has its own"
        assert served.text.startswith("<!doctype html><style>/* SPDX-License-Identifier: Apache-2.0 */")
        assert "@graalsystems/outputs standalone.css" in served.text
        assert f"--g-primary:{ours['primary']};" in served.text
        assert "--theme-primary:var(--g-primary);" in served.text
    assert set(asked) == {"northwind"}
    # What is kept and what is downloaded hold none of it.
    source = await owner.get(f"{API}/artifacts/{head}/versions/1/export")
    assert source.content == data


@pytest.mark.usefixtures("content_host")
async def test_colours_that_cannot_be_read_do_not_keep_a_page_from_opening(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import artifact_pages

    async def broken(*_: Any) -> Any:
        raise RuntimeError("the themes cannot be read")

    owner = await people(OWNER)
    token = token_of(await ask(owner, await a_page(page_store)))
    monkeypatch.setattr(artifact_pages, "resolve_theme", broken)
    served = await opened(client, token)
    assert (served.status_code, served.content) == (200, as_served(PAGE))
