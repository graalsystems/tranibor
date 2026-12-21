# SPDX-License-Identifier: Apache-2.0
"""A page opened by a headless Chromium, as the content host serves it, with no network (ADR 0309 §6).

The browser asks for one address, `<origin>/p/page`, and the check answers it with the document the content
host would serve for that mode (the kit's stylesheet and the organisation's theme written after the doctype,
`content/look.py`) and the page's own headers (`content/headers.py`: the sandbox, `connect-src 'none'`, fonts
from `/libs/` only). `/libs/<file>` is answered from the platform's closed list: the kit's script, the chart
library and the fonts (S97-03), and the faces of the organisation's title font (`/libs/theme/`, S102-15). Any
other request is refused before it leaves, and is a policy refusal: the network is never reached, and names
resolve to nothing.

Each of the four renders (light and dark, desktop and phone) is a context of its own, so that nothing passes
from one to the next. A render that does not settle in its time is a script error: a page that never ends.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

from . import contrast
from .findings import IMAGES_DIR, Finding, Image, Mode, Report

#: The widths a page is opened at, in CSS pixels, with the height of their window.
DESKTOP: Final = (1280, 800)
PHONE: Final = (390, 844)
RENDERS: Final[tuple[tuple[Mode, tuple[int, int]], ...]] = (
    ("light", DESKTOP),
    ("dark", DESKTOP),
    ("light", PHONE),
    ("dark", PHONE),
)
#: The renders kept as images, three as ADR 0309 §6 says.
KEPT: Final = (("light", DESKTOP[0]), ("dark", DESKTOP[0]), ("light", PHONE[0]))
#: How long a page may take to load, and to settle before it is read (a chart's animation lasts a second).
LOAD_S: Final = 15.0
SETTLE_S: Final = 1.2
READ_S: Final = 10.0
#: An overflow under this many pixels is a rounding, not a page wider than its window.
OVERFLOW_PX: Final = 2
#: The texts under the budget said per render, the worst first.
CONTRAST_PER_RENDER: Final = 5
#: Chromium's own switches: no name is resolved, no WebRTC address is gathered, nothing is fetched behind the
#: page's back. The requests a page makes are answered by `_answer`, never by the network.
ARGS: Final = (
    "--host-resolver-rules=MAP * ~NOTFOUND",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-domain-reliability",
    "--disable-sync",
    "--no-first-run",
)
PAGE_PATH: Final = "/p/page"
#: What the browser says of the platform's own walls or of a request already counted, not of the page: the
#: policy's `webrtc` directive Chromium does not know (ADR 0301, finding 5), a refused load, and the second
#: line of a refused `fetch`, whose first is the policy's.
PLATFORM_MESSAGES: Final = (
    "Unrecognized Content-Security-Policy directive",
    "Failed to load resource",
    "Fetch API cannot load",
)


@dataclass(frozen=True)
class PageInput:
    """What the platform hands the check for a page."""

    origin: str
    headers: Mapping[str, str]
    #: The document as the content host serves it, by mode.
    documents: Mapping[Mode, bytes]
    #: The libraries a page may load, by their address under `/libs/` (`chart-4.6.3.min.js`, and the title
    #: font's faces, `theme/<org>/<sha256>.woff2`).
    libraries: Mapping[str, bytes]


def _media_type(path: str) -> str:
    return "font/woff2" if path.endswith(".woff2") else "text/javascript; charset=utf-8"


def probe_script() -> str:
    return resources.files(__package__).joinpath("probe.js").read_text(encoding="utf-8")


class _Render:
    """What one render heard: errors thrown, messages, requests refused."""

    def __init__(self, page_input: PageInput, mode: Mode) -> None:
        self.input = page_input
        self.mode = mode
        self.errors: list[str] = []
        self.refused: list[str] = []

    async def answer(self, route: Any) -> None:
        """The only server the browser has. The page and its libraries; everything else is refused."""
        url = route.request.url
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin == self.input.origin and parts.path == PAGE_PATH:
            await route.fulfill(
                status=200,
                headers={**self.input.headers, "Content-Type": "text/html; charset=utf-8"},
                body=self.input.documents[self.mode],
            )
            return
        if origin == self.input.origin and parts.path.startswith("/libs/"):
            library = self.input.libraries.get(parts.path.removeprefix("/libs/"))
            if library is not None:
                await route.fulfill(
                    status=200,
                    headers={
                        "Content-Type": _media_type(parts.path),
                        "Access-Control-Allow-Origin": "*",
                        "X-Content-Type-Options": "nosniff",
                    },
                    body=library,
                )
                return
            self.errors.append(f"the page loads {parts.path}, which is not one of the platform's libraries")
            await route.fulfill(status=404, body=b"")
            return
        self.refused.append(url[:200])
        await route.abort("blockedbyclient")


def _findings_of(read: Mapping[str, Any], mode: Mode, width: int) -> list[Finding]:
    out: list[Finding] = []
    scroll = int(read.get("scrollWidth") or 0)
    window = int(read.get("width") or width)
    if scroll - window > OVERFLOW_PX:
        out.append(
            Finding(
                kind="overflow",
                message=f"The page is {scroll - window} px wider than a {width} px window",
                mode=mode,
                width=width,
                target=read.get("widest"),
                measured=float(scroll),
                expected=float(window),
            )
        )
    for chart in read.get("empty") or []:
        out.append(
            Finding(
                kind="empty_chart",
                message=f"{str(chart.get('why') or 'a chart with no mark').capitalize()}",
                mode=mode,
                width=width,
                target=chart.get("target"),
            )
        )
    dark_canvas = mode == "dark" and "dark" in str(read.get("scheme") or "")
    canvas = contrast.DARK_CANVAS if dark_canvas else contrast.WHITE
    low: list[tuple[float, float, contrast.Sample]] = []
    for raw in read.get("texts") or []:
        sample = contrast.Sample(
            target=str(raw.get("target") or ""),
            text=str(raw.get("text") or ""),
            colour=str(raw.get("colour") or ""),
            backgrounds=tuple(str(b) for b in raw.get("backgrounds") or []),
            size_px=float(raw.get("size_px") or 16),
            weight=int(raw.get("weight") or 400),
            over_image=bool(raw.get("over_image")),
        )
        judged = contrast.measured(sample, canvas)
        if judged is not None and judged[0] < judged[1]:
            low.append((judged[0], judged[1], sample))
    for ratio, needed, sample in sorted(low, key=lambda found: found[0])[:CONTRAST_PER_RENDER]:
        out.append(
            Finding(
                kind="low_contrast",
                message=f"“{sample.text}” has a contrast of {ratio:.2f}:1, under {needed:g}:1",
                mode=mode,
                width=width,
                target=sample.target,
                measured=round(ratio, 2),
                expected=needed,
            )
        )
    return out


async def _one(
    browser: Any, page_input: PageInput, mode: Mode, size: tuple[int, int], out: Path
) -> tuple[list[Finding], Image | None]:
    width, height = size
    render = _Render(page_input, mode)
    context = await browser.new_context(
        viewport={"width": width, "height": height},
        color_scheme=mode,
        java_script_enabled=True,
        bypass_csp=False,
        service_workers="block",
        accept_downloads=False,
    )
    found: list[Finding] = []
    image: Image | None = None
    try:
        await context.route("**/*", render.answer)
        page = await context.new_page()
        page.on("pageerror", lambda error: render.errors.append(str(error)))

        def heard(message: Any) -> None:
            if message.type != "error":
                return
            text = str(message.text)
            if text.startswith(PLATFORM_MESSAGES):
                return
            if text.startswith("Refused to") or "violates the following Content Security Policy" in text:
                render.refused.append(text)
            else:
                render.errors.append(text)

        page.on("console", heard)
        try:
            await page.goto(f"{page_input.origin}{PAGE_PATH}", wait_until="load", timeout=LOAD_S * 1000)
            await asyncio.sleep(SETTLE_S)
            # The kit's fonts load lazily: what is measured and drawn is the page in its own faces.
            await asyncio.wait_for(page.evaluate("document.fonts.ready.then(() => true)"), timeout=READ_S)
            read = await asyncio.wait_for(page.evaluate(probe_script()), timeout=READ_S)
            found.extend(_findings_of(read, mode, width))
            if (mode, width) in KEPT:
                images = out / IMAGES_DIR
                images.mkdir(parents=True, exist_ok=True)
                path = images / f"page-{mode}-{width}.png"
                await asyncio.wait_for(page.screenshot(path=str(path), full_page=False), timeout=READ_S)
                image = Image.of(path, width, height, mode=mode, viewport=width)
        except TimeoutError as stuck:
            render.errors.append(f"the page did not settle in time ({type(stuck).__name__})")
        except Exception as failed:  # a page that crashed the tab, or that navigated itself away
            render.errors.append(f"the page could not be read: {str(failed).splitlines()[0][:200]}")
    finally:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(context.close(), timeout=READ_S)
    for error in dict.fromkeys(render.errors):
        found.append(Finding(kind="script_error", message=error, mode=mode, width=width))
    for refused in dict.fromkeys(render.refused):
        found.append(Finding(kind="policy_refusal", message=refused, mode=mode, width=width))
    return found, image


async def check_page(page_input: PageInput, out: Path, report: Report) -> None:
    """The four renders, one after the other, in one browser started for this check alone."""
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, args=list(ARGS))
        try:
            for mode, size in RENDERS:
                found, image = await _one(browser, page_input, mode, size, out)
                for finding in found:
                    report.add(finding)
                if image is not None:
                    report.keep(image)
        finally:
            with contextlib.suppress(Exception):
                await browser.close()


__all__ = ["DESKTOP", "KEPT", "PHONE", "RENDERS", "PageInput", "check_page", "probe_script"]
