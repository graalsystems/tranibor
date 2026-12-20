# SPDX-License-Identifier: Apache-2.0
"""The headers of what the content host answers (ADR 0301 points 4 to 7), as pure functions.

A page is hostile until proven otherwise, and these headers are one of its two walls (the frame's
attributes, `shell_document`, are the other): each function returns the whole set for one kind of answer,
and no answer of the content host is built without one of them.
"""

from __future__ import annotations

import re
from html import escape

from ..theme import Mode

#: The powerful features a page never gets, denied twice: by the frame's `allow` attribute and by the
#: response's `Permissions-Policy`.
DENIED_FEATURES = (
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
PERMISSIONS_POLICY = ", ".join(f"{feature}=()" for feature in DENIED_FEATURES)
ALLOW = "; ".join(f"{feature} 'none'" for feature in DENIED_FEATURES)

#: One source of a policy: an origin, with no character that would end the directive or add a source.
_SOURCE = re.compile(r"https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?")


def _source(origin: str) -> str:
    if not _SOURCE.fullmatch(origin):
        raise ValueError(f"`{origin}` is not an origin a policy can name")
    return origin


def _answer(policy: tuple[str, ...], *, frame_only: bool) -> dict[str, str]:
    headers = {
        "Content-Security-Policy": "; ".join(policy),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "Permissions-Policy": PERMISSIONS_POLICY,
        # Firefox then resolves no name in advance, whatever the page asks; the two others do not read it.
        "X-DNS-Prefetch-Control": "off",
    }
    if frame_only:
        headers["Vary"] = "Sec-Fetch-Dest"
    return headers


def shell_headers(content_origin: str, console_origin: str) -> dict[str, str]:
    """Point 4: no script, one frame, and only the content host in it whoever navigates it."""
    return _answer(
        (
            "default-src 'none'",
            "style-src 'unsafe-inline'",
            f"frame-src {_source(content_origin)}",
            f"frame-ancestors {_source(console_origin)}",
        ),
        frame_only=True,
    )


def page_headers(content_origin: str, console_origin: str) -> dict[str, str]:
    """Point 5: the frame's walls, repeated by the response so that they do not depend on the element.

    `frame-ancestors` names the console beside the shell: a browser checks every ancestor of the frame, not
    its parent alone, so a page that named the shell only was refused by the three engines (S95-15).
    `font-src` names `/libs/` beside `data:`: Geist, which the style of `look.py` names, is served there
    (S97-03)."""
    origin = _source(content_origin)
    return _answer(
        (
            "sandbox allow-scripts",
            "default-src 'none'",
            f"script-src 'unsafe-inline' {origin}/libs/",
            "style-src 'unsafe-inline'",
            "img-src data: blob:",
            "media-src data: blob:",
            # The kit's fonts (ADR 0309 §4): a font holds no script and reaches nothing.
            f"font-src data: {origin}/libs/",
            "connect-src 'none'",
            "form-action 'none'",
            "base-uri 'none'",
            "frame-src 'none'",
            "worker-src 'none'",
            "object-src 'none'",
            "webrtc 'block'",
            f"frame-ancestors {origin} {_source(console_origin)}",
        ),
        frame_only=True,
    )


def inert_headers(content_origin: str, console_origin: str) -> dict[str, str]:
    """A page refused only for its sources, opened inert (S102-14, ADR 0338 §5): a page's walls, and no script
    at all, the page's own or one of `/libs/`.

    `sandbox` without `allow-scripts` and `script-src 'none'` each stop every script: inline, from a file, an
    event handler, a `javascript:` address. Nothing is fetched but what `data:` holds and the kit's fonts
    (`look.py`); there is no `connect-src`, so `default-src 'none'` closes every connection, and no form is
    sent. Navigating the frame elsewhere is the shell's to refuse (`frame-src`, `shell_headers`), as for a
    page that runs."""
    origin = _source(content_origin)
    return _answer(
        (
            "sandbox",
            "default-src 'none'",
            "script-src 'none'",
            "style-src 'unsafe-inline'",
            "img-src data:",
            f"font-src data: {origin}/libs/",
            "form-action 'none'",
            "base-uri 'none'",
            f"frame-ancestors {origin} {_source(console_origin)}",
        ),
        frame_only=True,
    )


def report_headers(content_origin: str, console_origin: str, renderer: str) -> dict[str, str]:
    """A report's page (S97-06, ADR 0309 §3): a page's walls, and nothing of the report runs.

    `script-src` names the renderer's one file and no `'unsafe-inline'`: the page is the platform's, its data
    is inert JSON, and no other script, inline or from `/libs/`, would run even if a text of the report became
    markup. `require-trusted-types-for 'script'` with no policy makes every HTML sink throw where a browser
    enforces Trusted Types: the renderer has none, and one added by mistake would fail rather than parse a
    text. The renderer draws no image: `img-src` and `media-src` name nothing."""
    origin = _source(content_origin)
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*\.js", renderer):
        raise ValueError(f"`{renderer}` is not the name of a renderer's file")
    return _answer(
        (
            "sandbox allow-scripts",
            "default-src 'none'",
            f"script-src {origin}/libs/{renderer}",
            "style-src 'unsafe-inline'",
            "img-src 'none'",
            "media-src 'none'",
            f"font-src {origin}/libs/",
            "connect-src 'none'",
            "form-action 'none'",
            "base-uri 'none'",
            "frame-src 'none'",
            "worker-src 'none'",
            "object-src 'none'",
            "webrtc 'block'",
            "require-trusted-types-for 'script'",
            "trusted-types 'none'",
            f"frame-ancestors {origin} {_source(console_origin)}",
        ),
        frame_only=True,
    )


def refusal_headers(content_origin: str, console_origin: str, *, frame_only: bool = True) -> dict[str, str]:
    """What is not served, a frame's refusal and any other path alike: a document that can do nothing,
    framed by the shell and the console at most."""
    return _answer(
        (
            "sandbox",
            "default-src 'none'",
            "form-action 'none'",
            "base-uri 'none'",
            f"frame-ancestors {_source(console_origin)} {_source(content_origin)}",
        ),
        frame_only=frame_only,
    )


def library_headers() -> dict[str, str]:
    """Point 7: a page's origin is opaque, so its browser asks for the script or the font across origins (a
    font is always fetched in CORS mode). The name of a library's file holds its version, so its bytes never
    change."""
    return {
        "Access-Control-Allow-Origin": "*",
        "Cache-Control": "public, max-age=31536000, immutable",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }


def shell_document(
    content_origin: str, token: str, mode: Mode | None = None, *, inert: bool = False
) -> bytes:
    """The shell: no script, and one frame that gives the page nothing (points 4 and 5), but the mode of the
    console it is shown in. The frame of an inert page (ADR 0338 §5) does not even allow scripts: the shell's
    own document runs none, so it holds the page the same way, by its `src`, with an empty `sandbox`."""
    query = f"?mode={mode}" if mode else ""
    sandbox = "" if inert else "allow-scripts"
    address = escape(f"{_source(content_origin)}/p/{token}{query}", quote=True)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Page</title>'
        "<style>html,body{margin:0;height:100%}iframe{display:block;border:0;width:100%;height:100%}</style>"
        f'</head><body><iframe title="Page" src="{address}" sandbox="{sandbox}" '
        f'referrerpolicy="no-referrer" allow="{escape(ALLOW, quote=True)}"></iframe></body></html>'
    ).encode()


#: The same for an expired address, a foreign one, one that never existed and a request no frame made.
REFUSAL = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Not available</title>'
    b'<meta name="color-scheme" content="light dark"></head>'
    b"<body><p>This page is not available. Open it again from the console.</p></body></html>"
)
