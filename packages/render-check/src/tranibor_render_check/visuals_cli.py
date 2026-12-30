# SPDX-License-Identifier: Apache-2.0
"""`tranibor-visuals carousel|reel --from INPUT --to OUTPUT`: a job step that draws what an agent wrote
(ADR 0399).

It reads the step's input `INPUT` (`.tranibor/inputs/INPUT.json`) and writes in `.tranibor/outputs/`:

- `carousel`: `OUTPUT.pdf`, the document LinkedIn takes, and `OUTPUT_1.jpg`, `OUTPUT_2.jpg`…, the pictures
  Instagram takes, 1080 × 1350 each;
- `reel`: `OUTPUT.mp4`, 1080 × 1920, H.264 with a silent sound track.

No model, no network, no credential: the same content gives the same pages. A text too long for its page is
drawn smaller, down to the last of `SCALES`; past that the step fails and says which page to shorten. Exit 0
once everything is written; 1 otherwise, with the reason on stderr, which the platform shows as the step's.

With `--problem OUTPUT` instead of `--to`, it draws nothing: it writes the reason a content cannot be drawn as
the inline output `OUTPUT`, or no output when it can, and ends well. A workflow sends the content back to its
author on it, who reads why: an agent sent back by a failed step would not.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from importlib import resources
from pathlib import Path
from typing import Any, Final

from .cli import IMAGE_BROWSERS, IMAGE_LIBS
from .page import ARGS
from .visuals import (
    Brand,
    Content,
    ContentError,
    brand_of,
    carousel_html,
    carousel_of,
    frames,
    reel_html,
    reel_of,
)

RUN: Final = Path(".tranibor")
PAGE: Final = (1080, 1350)
SCREEN: Final = (1080, 1920)
#: The sizes a page's text is tried at, the largest first.
SCALES: Final = (1.0, 0.92, 0.84, 0.76)
JPEG_QUALITY: Final = 90
FRAMES_PER_SECOND: Final = 30
ENCODE_S: Final = 300.0
#: The font files of `--libs`, by the family the stylesheet names; without them the system's fonts are used.
FACES: Final = {"Geist": "geist-latin-wght-", "Geist Mono": "geist-mono-latin-wght-"}
_NAME: Final = re.compile(r"[a-z][a-z0-9_]{0,40}")
#: Sets the largest scale at which the section's text fits; answers the text that still does not.
FIT: Final = """(section, scales) => {
  const body = section.querySelector('.body');
  const over = () => [body, ...body.querySelectorAll('*:not(svg):not(svg *)')].find((el) =>
    el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).display !== 'inline'
    || el === body && el.scrollHeight > el.clientHeight + 1);
  for (const scale of scales) {
    section.style.setProperty('--k', scale);
    if (!over()) return null;
  }
  return over().textContent.trim().slice(0, 60);
}"""


def styles(libs: Path) -> str:
    faces = []
    for family, prefix in FACES.items():
        for path in sorted(libs.glob(f"{prefix}*.woff2"))[-1:]:
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            faces.append(
                f"@font-face{{font-family:'{family}';font-weight:100 900;"
                f"src:url(data:font/woff2;base64,{encoded}) format('woff2')}}"
            )
    return "".join(faces) + resources.files(__package__).joinpath("visuals.css").read_text(encoding="utf-8")


def source(name: str, run: Path) -> str:
    """The step's input `name`, whatever the extension its type gave it."""
    found = [path for path in sorted((run / "inputs").glob(f"{name}.*")) if path.stem == name]
    if not found:
        raise ContentError(f"the step has no input `{name}`: declare it in the transition's `inputs`")
    try:
        return found[0].read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise ContentError(f"the input `{name}` is not a text") from None


async def _open(browser: Any, size: tuple[int, int]) -> Any:
    context = await browser.new_context(
        viewport={"width": size[0], "height": size[1]}, service_workers="block", accept_downloads=False
    )
    await context.route("**/*", lambda route: route.abort("blockedbyclient"))
    return await context.new_page()


async def _show(page: Any, document: str) -> None:
    await page.set_content(document, wait_until="load")
    await page.evaluate("document.fonts.ready.then(() => true)")


async def draw_carousel(
    browser: Any, content: Content, brand: Brand, css: str, base: Path | None
) -> list[Path]:
    page = await _open(browser, PAGE)
    await _show(page, carousel_html(content, brand, css))
    sections = await page.query_selector_all(".page")
    for number, section in enumerate(sections, 1):
        await _fit(section, f"page {number}")
    if base is None:
        return []
    written = [base.with_name(f"{base.name}.pdf")]
    await page.pdf(
        path=str(written[0]), width=f"{PAGE[0]}px", height=f"{PAGE[1]}px", print_background=True, tagged=True
    )
    for number, section in enumerate(sections, 1):
        written.append(base.with_name(f"{base.name}_{number}.jpg"))
        await section.screenshot(path=str(written[-1]), type="jpeg", quality=JPEG_QUALITY)
    return written


async def _fit(section: Any, where: str) -> None:
    over = await section.evaluate(FIT, list(SCALES))
    if over is not None:
        raise ContentError(f"{where}: “{over}” does not fit, even drawn smaller. Shorten its text")


async def draw_reel(browser: Any, content: Content, brand: Brand, css: str, base: Path | None) -> list[Path]:
    page = await _open(browser, SCREEN)
    with tempfile.TemporaryDirectory(prefix="visuals-") as work:
        plan: list[tuple[Path, float]] = []
        for number, scene in enumerate(content.parts, 1):
            for body, lasts in frames(scene, content.language):
                await _show(page, reel_html(content, brand, css, body))
                await _fit(await page.query_selector(".scene"), f"scene {number}")
                if base is None:
                    continue
                picture = Path(work) / f"{len(plan):03d}.png"
                await page.screenshot(path=str(picture))
                plan.append((picture, lasts))
        if base is None:
            return []
        written = base.with_name(f"{base.name}.mp4")
        await asyncio.to_thread(encode, plan, written)
    return [written]


def encode(plan: list[tuple[Path, float]], written: Path) -> None:
    """The pictures one after the other, each for its time, in the format both networks take."""
    listing = plan[0][0].with_name("pictures.txt")
    lines = [f"file '{picture.name}'\nduration {lasts:.3f}" for picture, lasts in plan]
    # The concat demuxer reads the last duration only when another entry follows it.
    listing.write_text("\n".join([*lines, f"file '{plan[-1][0].name}'"]) + "\n", encoding="utf-8")
    total = sum(lasts for _, lasts in plan)
    command = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-i", str(listing)]
    command += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    command += ["-vf", f"fps={FRAMES_PER_SECOND},format=yuv420p", "-c:v", "libx264", "-preset", "veryfast"]
    command += ["-crf", "20", "-c:a", "aac", "-t", f"{total:.3f}", "-movflags", "+faststart", "-threads", "2"]
    done = subprocess.run(  # noqa: S603 - a fixed program and paths this program made
        [*command, str(written)], capture_output=True, text=True, timeout=ENCODE_S, check=False
    )
    if done.returncode != 0:
        raise RuntimeError(f"the video could not be written: {done.stderr.strip()[-200:]}")


async def draw(kind: str, content: Content, brand: Brand, css: str, base: Path | None) -> list[Path]:
    """The files written; none without a `base`, once every text was seen to fit."""
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, args=list(ARGS))
        try:
            made = draw_carousel if kind == "carousel" else draw_reel
            return await made(browser, content, brand, css, base)
        finally:
            await browser.close()


def report(kind: str, content: Content, written: list[Path]) -> dict[str, Any]:
    """`.tranibor/job.json` (ADR 0056): what was measured, and what a person reads under the step."""
    count = len(content.parts)
    if kind == "carousel":
        facts: dict[str, Any] = {"pages": count}
        summary = f"“{content.title}”: a carousel of {count} pages, as a PDF and {count} pictures"
    else:
        lasts = round(sum(scene["seconds"] for scene in content.parts), 1)
        facts = {"scenes": count, "seconds": lasts}
        summary = f"“{content.title}”: a reel of {lasts:g} seconds, {count} scenes"
    facts["bytes"] = sum(path.stat().st_size for path in written)
    fits = {"name": "text_fits", "label": "Every text fits its page", "outcome": "passed"}
    return {"summary": summary, "facts": facts, "checks": [{**fits, "passed": count, "total": count}]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tranibor-visuals", description=(__doc__ or "").splitlines()[0])
    parser.add_argument("kind", choices=("carousel", "reel"))
    parser.add_argument(
        "--from", dest="source", required=True, help="the step's input that holds the content"
    )
    result = parser.add_mutually_exclusive_group(required=True)
    result.add_argument("--to", help="the output to write: lowercase letters, digits and `_`")
    result.add_argument("--problem", help="write nothing but this output: why the content cannot be drawn")
    parser.add_argument("--brand", help="a JSON object: name and colours")
    parser.add_argument("--logo", help="the source of an SVG, drawn at the foot of each page")
    parser.add_argument(
        "--libs", type=Path, default=Path(os.environ.get("TRANIBOR_RENDER_CHECK_LIBS", IMAGE_LIBS))
    )
    args = parser.parse_args(argv)
    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ and IMAGE_BROWSERS.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(IMAGE_BROWSERS)
    name = args.to or args.problem
    if not _NAME.fullmatch(name):
        parser.error("an output is a name of lowercase letters, digits and `_`")
    css, base = styles(args.libs), RUN / "outputs" / args.to if args.to else None
    try:
        brand = brand_of(args.brand, args.logo)
        raw = source(args.source, RUN)
    except ContentError as refused:  # the workflow's own mistake: its author's, not the content's
        print(str(refused), file=sys.stderr)
        return 1
    try:
        content = carousel_of(raw) if args.kind == "carousel" else reel_of(raw)
        if base is not None:
            base.parent.mkdir(parents=True, exist_ok=True)
        written = asyncio.run(draw(args.kind, content, brand, css, base))
    except (ContentError, RuntimeError) as refused:
        if base is not None or not isinstance(refused, ContentError):
            print(str(refused), file=sys.stderr)
            return 1
        done: dict[str, Any] = {"summary": f"Cannot be drawn: {refused}", "outputs": {name: str(refused)}}
    else:
        done = report(args.kind, content, written)
        if base is None:
            done["summary"] = f"“{content.title}” can be drawn"
            del done["facts"]["bytes"]
    (RUN / "job.json").write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    print(done["summary"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
