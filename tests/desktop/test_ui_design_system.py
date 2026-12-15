"""The desktop windows are on the graal design system: they link its stylesheet and hold no colour.

`graal.css` is a generated copy of `@graalsystems/outputs/standalone-auto.css` (the export script writes it);
the windows' own `style.css` keeps the layout, every colour comes from the system's `--g-*` variables.
"""

from __future__ import annotations

import pathlib
import re

import pytest

UI = pathlib.Path(__file__).resolve().parents[2] / "apps" / "desktop" / "ui"
PAGES = sorted(UI.glob("*.html"))
# A hex colour, or a colour function: the values live in the design system, never in a window.
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(", re.IGNORECASE)


def test_the_windows_are_found() -> None:
    assert {page.stem for page in PAGES} == {"connect-claude", "hosted", "welcome"}


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.stem)
def test_a_window_links_the_design_system_before_its_own_layout(page: pathlib.Path) -> None:
    html = page.read_text("utf-8")
    graal = html.find('href="graal.css"')
    layout = html.find('href="style.css"')
    assert 0 <= graal < layout, f"{page.name} must link graal.css, then style.css"


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.stem)
def test_a_window_uses_the_design_system_classes(page: pathlib.Path) -> None:
    html = page.read_text("utf-8")
    assert 'class="g-container"' in html and "g-btn g-btn--primary" in html
    assert 'class="g-input"' in html and 'class="g-label"' in html


@pytest.mark.parametrize("path", [*PAGES, UI / "style.css"], ids=lambda path: path.name)
def test_the_windows_hold_no_colour_literal(path: pathlib.Path) -> None:
    found = COLOUR.findall(path.read_text("utf-8"))
    assert not found, f"{path.name} spells a colour {found}: take it from graal.css (--g-*)"


def test_the_layout_sheet_reads_the_design_system_variables() -> None:
    css = (UI / "style.css").read_text("utf-8")
    assert "var(--g-" in css
