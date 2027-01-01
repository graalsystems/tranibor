# SPDX-License-Identifier: Apache-2.0
"""What a partner's own page is served with (ADR 0391 point 5, ADR 0392 §10, S112-40), as pure functions.

The content host and the preview of the command line (S112-48) both call these, so that what a partner sees
refused on their computer is what their customers' browsers refuse. The page is hostile until proven
otherwise: whatever is written in its policy or in its document is checked against a closed pattern here,
whoever hands it over.

**The policy** (`app_page_headers`) is a model's page's (`content/headers.py`, `page_headers`) but for
`script-src`: no `'unsafe-inline'`, and not the whole of `/libs/`, only the files the page names and the
digest of each of its inline scripts, taken by the platform's own reader (`plugins.apps.read_page`).

**A second policy goes with the digests.** A digest in `script-src` allows the inline script that has it,
and also, by the same rule of CSP 3, a script of ANY origin whose `integrity` attribute names it: a page
reads its own script, takes its digest and asks for `https://anywhere/?secret=…`, and the request leaves
(seen in Chromium and Firefox). So the header carries a second policy, which names the same `/libs/` files
and allows inline scripts, and no other address. A browser applies both: an inline script still needs its
digest (the first), and a script's address is one of the listed files (the second). The `'unsafe-inline'`
of the second allows nothing that the first does not.

**The document** (`with_style`) is the file's bytes, unchanged, with one `<style>` of the theme's variables
put in the page's prologue: after `<head>`; without one, after `<html>`; without either, after the doctype;
and with none of them, first. Nothing but white space, comments, the doctype and those two opening tags is
ever before it, so it is never inside a script and no digest changes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

#: The powerful features a page never gets (`content.headers.DENIED_FEATURES`: a test compares the two).
DENIED_FEATURES: Final = (
    "accelerometer",
    "ambient-light-sensor",
    "autoplay",
    "bluetooth",
    "browsing-topics",
    "camera",
    "clipboard-read",
    "clipboard-write",
    "compute-pressure",
    "display-capture",
    "encrypted-media",
    "fullscreen",
    "gamepad",
    "geolocation",
    "gyroscope",
    "hid",
    "identity-credentials-get",
    "idle-detection",
    "keyboard-map",
    "local-fonts",
    "magnetometer",
    "microphone",
    "midi",
    "otp-credentials",
    "payment",
    "picture-in-picture",
    "publickey-credentials-create",
    "publickey-credentials-get",
    "screen-wake-lock",
    "serial",
    "storage-access",
    "usb",
    "web-share",
    "window-management",
    "xr-spatial-tracking",
)
_ORIGIN = re.compile(r"https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?")
_SCRIPT = re.compile(r"/libs/[a-z0-9][a-z0-9._-]*\.m?js")
_DIGEST = re.compile(r"[A-Za-z0-9+/]{43}=")


@dataclass(frozen=True, slots=True)
class PageScripts:
    """What a page's policy names: the digests of its inline scripts and its `/libs/…` files."""

    digests: tuple[str, ...] = ()
    libraries: tuple[str, ...] = ()


def _checked(value: str, pattern: re.Pattern[str], what: str) -> str:
    if not pattern.fullmatch(value):
        raise ValueError(f"`{value}` is not {what} a policy can name")
    return value


def app_page_headers(
    content_origin: str,
    console_origin: str,
    script_digests: Sequence[str],
    libraries: Sequence[str],
) -> dict[str, str]:
    """Every header of the answer that serves a partner's page. `libraries` are the `/libs/<file>` paths the
    page names, each of the platform's closed list (the caller checks that); `ValueError` for anything that
    cannot be written in a policy.

    `frame-ancestors` names the platform's own shell beside the console, since a browser checks every
    ancestor of a frame: the shell, whose `frame-src` keeps the page from navigating its frame elsewhere."""
    origin = _checked(content_origin, _ORIGIN, "an origin")
    console = _checked(console_origin, _ORIGIN, "an origin")
    files = [f"{origin}{_checked(file, _SCRIPT, 'a script')}" for file in libraries]
    hashes = [f"'sha256-{_checked(digest, _DIGEST, 'a digest')}'" for digest in script_digests]
    policy = "; ".join(
        (
            "sandbox allow-scripts",
            "default-src 'none'",
            "script-src " + (" ".join(files + hashes) or "'none'"),
            "style-src 'unsafe-inline'",
            "img-src data: blob:",
            "media-src data: blob:",
            f"font-src data: {origin}/libs/",
            "connect-src 'none'",
            "form-action 'none'",
            "base-uri 'none'",
            "frame-src 'none'",
            "worker-src 'none'",
            "object-src 'none'",
            "webrtc 'block'",
            f"frame-ancestors {origin} {console}",
        )
    )
    if hashes:  # the module's note: without this, a digest opens every origin
        policy += ", script-src " + " ".join(["'unsafe-inline'", *files])
    return {
        "Content-Security-Policy": policy,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "Permissions-Policy": ", ".join(f"{feature}=()" for feature in DENIED_FEATURES),
        "X-DNS-Prefetch-Control": "off",
        "Vary": "Sec-Fetch-Dest",
    }


# -- the theme's variables --------------------------------------------------------------------------------

PageMode = Literal["light", "dark"]
_MODES: Final[tuple[PageMode, ...]] = ("light", "dark")
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
_ROLE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_FONT_FILE = re.compile(r"[a-z0-9][a-z0-9._-]*\.woff2")
#: The closed list of families: the variable each one is read by, and what stands in for it.
FONT_FAMILIES: Final[Mapping[str, tuple[str, str]]] = {
    "Geist Variable": ("--g-font-sans", "ui-sans-serif,system-ui,sans-serif"),
    "Geist Mono Variable": ("--g-font-mono", "ui-monospace,monospace"),
}


def _luminance(colour: str) -> float:
    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else float(((channel + 0.055) / 1.055) ** 2.4)

    red, green, blue = (linear(int(colour[at : at + 2], 16) / 255) for at in (1, 3, 5))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def text_on(colour: str) -> str:
    """White or black, whichever reads better on `colour` (`#rrggbb`), as the app's shell chooses."""
    light = _luminance(colour)
    return "#ffffff" if 1.05 / (light + 0.05) >= (light + 0.05) / 0.05 else "#000000"


def _variables(colours: Mapping[str, str], mode: PageMode, accent: str | None) -> str:
    said = {
        role: value
        for role, value in colours.items()
        if _ROLE.fullmatch(role) and isinstance(value, str) and _COLOUR.fullmatch(value)
    }
    if accent is not None and _COLOUR.fullmatch(accent):
        said |= {"primary": accent, "primary-hover": accent, "primary-foreground": text_on(accent)}
    return (
        f":root{{color-scheme:{mode};" + "".join(f"--g-{role}:{value};" for role, value in said.items()) + "}"
    )


def _fonts(files: Mapping[str, str]) -> str:
    faces, named = "", ""
    for family, (variable, fallback) in FONT_FAMILIES.items():
        file = files.get(family)
        if file is None or not _FONT_FILE.fullmatch(file):
            continue
        faces += (
            f'@font-face{{font-family:"{family}";src:url("/libs/{file}") format("woff2");'
            "font-weight:100 900;font-style:normal;font-display:swap}"
        )
        named += f'{variable}:"{family}",{fallback};'
    return f"{faces}:root{{{named}}}" if named else ""


def page_style(
    colours: Mapping[PageMode, Mapping[str, str]],
    mode: str | None,
    *,
    accent: str | None = None,
    fonts: Mapping[str, str] | None = None,
) -> bytes:
    """The `<style>` of a partner's page: the roles of the theme as `--g-*`, `accent` (the installation's
    colour) as the primary one, and the platform's fonts (`fonts`: family → file of `/libs/`). `mode` is
    `light` or `dark`; anything else writes both and the browser's preference chooses.

    A role, a colour, a family or a file that does not match its closed pattern is left out: no value can
    end the element, add a rule or load anything."""
    asked: PageMode | None = next((each for each in _MODES if each == mode), None)
    if asked is not None:
        said = _variables(colours.get(asked, {}), asked, accent)
    else:
        light, dark = (_variables(colours.get(each, {}), each, accent) for each in _MODES)
        said = f"{light}@media (prefers-color-scheme:dark){{{dark}}}"
    return f"<style>{_fonts(fonts or {})}{said}</style>".encode("ascii")


# What may stand before and between the opening tags. Possessive: a page is hostile, nothing is tried twice.
_BLANK = rb"(?:[\t\n\f\r ]|<!--.*?-->|<\?[^>]*+>)*+"
_ATTRIBUTES = rb"""(?:[^>"']|"[^"]*+"|'[^']*+')*+"""
_PROLOGUE = re.compile(
    rb"(?:\xef\xbb\xbf)?"
    + b"(?:" + _BLANK + rb"<!doctype" + _ATTRIBUTES + b">)?+"
    + b"(?:" + _BLANK + rb"<html(?![^\t\n\f\r />])" + _ATTRIBUTES + b">)?+"
    + b"(?:" + _BLANK + rb"<head(?![^\t\n\f\r />])" + _ATTRIBUTES + b">)?+",
    re.IGNORECASE | re.DOTALL,
)  # fmt: skip


def with_style(document: bytes, style: bytes) -> bytes:
    """`document` with `style` at the start of its head (the module's note says where without one), every
    other byte as it was."""
    found = _PROLOGUE.match(document)
    at = found.end() if found else 0
    return document[:at] + style + document[at:]
