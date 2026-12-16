# SPDX-License-Identifier: Apache-2.0
"""The organisation's colours, given to a page as it is served (S95-19, ADR 0301).

A page reaches nothing, so it cannot ask for them: the platform writes them in its document, as CSS
variables named after the roles of the console's theme (`--theme-primary`, `--theme-chart-1`…). A page that
names none of them is shown as it was written, and one that defines a variable of the same name keeps its
own: the style goes first. The bytes that are kept, their digest and what a download holds never change, so a
page gives each variable a fallback, and an organisation that changes its colours changes them in its pages.

The style follows the doctype: before it, a browser would read the page in quirks mode.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Final, get_args

from ..theme import Mode, effective_tokens

#: What a page may name. A page written once is opened for years: a role is added here, never renamed.
ROLES: Final = (
    *("background", "surface-1", "border", "foreground", "muted-foreground"),
    *("primary", "primary-foreground", "primary-subtle", "success", "warning", "danger"),
    *("chart-1", "chart-2", "chart-3", "chart-4", "chart-5"),
)
PREFIX: Final = "--theme-"
MODES: Final[tuple[Mode, ...]] = get_args(Mode)

_COLOUR = re.compile(r"#[0-9a-f]{6}", re.IGNORECASE)
#: The doctype, with what a parser skips before it. Nothing here is tried twice (`*+`): a page is hostile.
_DOCTYPE = re.compile(
    rb"(?:\xef\xbb\xbf)?(?:\s|<!--.*?-->|<\?[^>]*+>)*+<!doctype[^>]*+>", re.IGNORECASE | re.DOTALL
)


def mode_of(asked: str | None) -> Mode | None:
    """The mode the console says it is in; anything else is none, and the browser's preference decides."""
    return next((mode for mode in MODES if mode == asked), None)


def _variables(theme: Mapping[str, Any], mode: Mode) -> str:
    colours = effective_tokens(theme, mode)
    said = ((role, colours.get(role, "")) for role in ROLES)
    # A value that is not a colour never reaches the document, whoever provided the theme.
    return (
        ":root{"
        + "".join(f"{PREFIX}{role}:{value};" for role, value in said if _COLOUR.fullmatch(value))
        + "}"
    )


def style(theme: Mapping[str, Any], mode: Mode | None) -> bytes:
    """The variables of `mode`; of both, chosen by the browser's preference, when the console said none."""
    if mode is not None:
        css = _variables(theme, mode)
    else:
        css = f"{_variables(theme, 'light')}@media (prefers-color-scheme:dark){{{_variables(theme, 'dark')}}}"
    return f"<style>{css}</style>".encode()


def dressed(document: bytes, style_: bytes) -> bytes:
    """`document` with the style after its doctype, or first when it has none."""
    doctype = _DOCTYPE.match(document)
    at = doctype.end() if doctype else 0
    return document[:at] + style_ + document[at:]
