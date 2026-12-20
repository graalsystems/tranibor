# SPDX-License-Identifier: Apache-2.0
"""The design system's look, given to a page as it is served (S95-19, S97-03; ADR 0301, ADR 0309 §4).

A page reaches nothing, so it cannot ask for it, and its policy links no stylesheet: the platform writes it in
its document, in one `<style>`:

1. the design system's standalone stylesheet (`@graalsystems/outputs`, listed under `stylesheets` in
   `libs/manifest.json`): the `--g-*` variables with their defaults, a small base, and the `.g-*` classes;
2. `@font-face` rules for Geist and Geist Mono, the families the stylesheet names, served from `/libs/` (the
   page's `font-src` names it);
3. the organisation's theme as `--g-*` variables, every role the console's theme has, its radii, and
   `--theme-*` (`--theme-primary`, `--theme-chart-1`…) as aliases of the roles they named before the design
   system was written in: a page written once is opened for years, so a role is added here, never renamed;
4. the theme's title font (S102-15): `@font-face` rules for the faces the content host serves under
   `/libs/theme/` (`theme_fonts.py`), and `--g-font-title`, `--g-font-title-weight`, which the stylesheet
   already gives `h1`…`h6` and `.g-title`. A theme without one writes nothing of it.

A page that defines a variable or a class of the same name keeps its own: the style goes first. The bytes that
are kept, their digest and what a download holds never change, so a page gives each variable a fallback, and
an organisation that changes its colours changes them in its pages.

The style follows the doctype: before it, a browser would read the page in quirks mode.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from functools import cache
from typing import Any, Final, get_args

from ..theme import Mode, effective_tokens
from . import libraries, theme_fonts

#: The roles `--theme-*` names and the tool tells the model of. Every role of the theme is written as `--g-*`.
ROLES: Final = (
    *("background", "surface-1", "border", "foreground", "muted-foreground"),
    *("primary", "primary-foreground", "primary-subtle", "success", "warning", "danger"),
    *("chart-1", "chart-2", "chart-3", "chart-4", "chart-5"),
)
PREFIX: Final = "--theme-"
#: The design system's prefix (ADR 0299).
KIT_PREFIX: Final = "--g-"
MODES: Final[tuple[Mode, ...]] = get_args(Mode)
#: The families the stylesheet names (`--g-font-sans`, `--g-font-mono`), by the manifest's name of their file.
FONTS: Final = (
    ("Geist Variable", "@fontsource-variable/geist"),
    ("Geist Mono Variable", "@fontsource-variable/geist-mono"),
)
#: The radii a theme may set, and their bounds (the design system's `toCss`).
RADII: Final = (("control", 8), ("surface", 12), ("pill", 999))

_COLOUR = re.compile(r"#[0-9a-f]{6}", re.IGNORECASE)
_ROLE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
#: The doctype, with what a parser skips before it. Nothing here is tried twice (`*+`): a page is hostile.
_DOCTYPE = re.compile(
    rb"(?:\xef\xbb\xbf)?(?:\s|<!--.*?-->|<\?[^>]*+>)*+<!doctype[^>]*+>", re.IGNORECASE | re.DOTALL
)


def mode_of(asked: str | None) -> Mode | None:
    """The mode the console says it is in; anything else is none, and the browser's preference decides."""
    return next((mode for mode in MODES if mode == asked), None)


def _variables(theme: Mapping[str, Any], mode: Mode) -> str:
    colours = effective_tokens(theme, mode)
    # A value that is not a colour never reaches the document, whoever provided the theme.
    said = {
        role: value for role, value in colours.items() if _ROLE.fullmatch(role) and _COLOUR.fullmatch(value)
    }
    return (
        f":root{{color-scheme:{mode};"
        + "".join(f"{KIT_PREFIX}{role}:{value};" for role, value in said.items())
        + "".join(f"{PREFIX}{role}:var({KIT_PREFIX}{role});" for role in ROLES if role in said)
        + "}"
    )


def _radii(theme: Mapping[str, Any]) -> str:
    given = theme.get("radius")
    if not isinstance(given, Mapping):
        return ""
    said = "".join(
        f"{KIT_PREFIX}radius-{name}:{value}px;"
        for name, most in RADII
        if type(value := given.get(name)) is int and 0 <= value <= most
    )
    return f":root{{{said}}}" if said else ""


def _faces(served: Mapping[str, libraries.Library]) -> str:
    files = {library.name: file for file, library in reversed(list(served.items()))}
    return "".join(
        f'@font-face{{font-family:"{family}";src:url("/libs/{files[name]}") format("woff2");'
        "font-weight:100 900;font-style:normal;font-display:swap}"
        for family, name in FONTS
        if name in files
    )


def _title(theme: Mapping[str, Any], faces: Sequence[theme_fonts.ServedFace]) -> str:
    """The theme's title font: a face per file the content host serves, and the variables that name it. The
    family and every value were checked by `theme_fonts.title_font`; a face's address is the content
    host's."""
    font = theme_fonts.title_font(theme)
    if font is None:
        return ""
    rules = "".join(
        f'@font-face{{font-family:"{font.family}";src:url("{face.url}") format("woff2");'
        f"font-weight:{face.weight};font-style:{face.style};font-display:swap}}"
        for face in faces
        if theme_fonts.ROUTE.fullmatch(face.url) and face.style in ("normal", "italic")
    )
    return (
        f'{rules}:root{{{KIT_PREFIX}font-title:"{font.family}",var({KIT_PREFIX}font-sans);'
        f"{KIT_PREFIX}font-title-weight:{font.weight};}}"
    )


@cache
def kit_stylesheet() -> str:
    """What every page starts with: the design system's stylesheet, then its fonts from `/libs/`. The shipped
    files are read once, at the first page."""
    sheet = next(iter(libraries.stylesheets().values()), None)
    return (sheet.content.decode("utf-8") if sheet else "") + _faces(libraries.load())


def style(theme: Mapping[str, Any], mode: Mode | None, faces: Sequence[theme_fonts.ServedFace] = ()) -> bytes:
    """The kit, then the theme's radii, title font and variables of `mode`; of both, chosen by the browser's
    preference, when the console said none. `faces` are the title font's faces the content host serves
    (`theme_fonts.served_faces`)."""
    if mode is not None:
        colours = _variables(theme, mode)
    else:
        colours = (
            f"{_variables(theme, 'light')}@media (prefers-color-scheme:dark){{{_variables(theme, 'dark')}}}"
        )
    return f"<style>{kit_stylesheet()}{_radii(theme)}{_title(theme, faces)}{colours}</style>".encode()


def dressed(document: bytes, style_: bytes) -> bytes:
    """`document` with the style after its doctype, or first when it has none."""
    doctype = _DOCTYPE.match(document)
    at = doctype.end() if doctype else 0
    return document[:at] + style_ + document[at:]
