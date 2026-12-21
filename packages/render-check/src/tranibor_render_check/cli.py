# SPDX-License-Identifier: Apache-2.0
"""`tranibor-render-check INPUT OUTPUT`: a directory in, `OUTPUT/findings.json` and its images out.

`INPUT/request.json` says what to open, every path in it a file name of `INPUT`:

    {"page": {"origin": "https://content.render-check.invalid", "headers": {...},
              "documents": {"light": "light.html", "dark": "dark.html"},
              "fonts": {"theme/<org>/<sha256>.woff2": "font-1.woff2"}},
     "exports": [{"format": "pptx", "file": "export.pptx"}]}

A page, its exports, or both (a report, S97-06). `fonts` are the faces of the organisation's title font,
served under `/libs/` at the address the page loads them from, each named by the digest of its bytes. The
program reads nothing else but the platform's libraries (`--libs`), writes nothing else, and needs no network
and no credential: the runner fetched the input and posts the output. Exit 0 once `findings.json` is written,
whatever it says; 2 when the input could not be understood, with a document that says so.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Final, cast, get_args

from .findings import OfficeFormat, Report

#: Where the job image puts the platform's libraries and Playwright's browser (`Dockerfile`).
IMAGE_LIBS: Final = Path("/opt/render-check/libs")
IMAGE_BROWSERS: Final = Path("/opt/render-check/browsers")
REQUEST: Final = "request.json"
FORMATS: Final = get_args(OfficeFormat)
#: What `/libs/` answers in the content host, by extension: scripts and fonts (ADR 0301 point 7, ADR 0309 §4).
SERVED: Final = frozenset({".js", ".woff2"})
#: Where a face of the organisation's title font is loaded from under `/libs/` (`content/theme_fonts.py`).
THEME_FACE: Final = re.compile(r"theme/(?:_|[a-z0-9][a-z0-9-]{0,62})/([0-9a-f]{64})\.woff2")


class InputError(ValueError):
    """The input directory does not hold a request this program understands."""


def _file(base: Path, name: object) -> Path:
    """A file of the input directory, named by its name alone: nothing above it, nothing linked."""
    if not isinstance(name, str) or not name or "/" in name or "\\" in name or name.startswith("."):
        raise InputError(f"`{name}` is not a file name of the input")
    path = base / name
    if path.is_symlink() or not path.is_file():
        raise InputError(f"`{name}` is not in the input")
    return path


def libraries(directory: Path | None) -> dict[str, bytes]:
    """The files a page may load from `/libs/` (the kit's script, the chart library, the fonts), by file name;
    none when the directory is absent."""
    if directory is None or not directory.is_dir():
        return {}
    return {
        p.name: p.read_bytes()
        for p in sorted(directory.iterdir())
        if p.suffix in SERVED and p.is_file() and not p.is_symlink()
    }


def theme_faces(source: Path, fonts: object) -> dict[str, bytes]:
    """The title font's faces the request names, by their address under `/libs/`: each named by the digest of
    its bytes, as the content host names it."""
    if not fonts:
        return {}
    if not isinstance(fonts, dict):
        raise InputError("a page's fonts are given by their address")
    faces: dict[str, bytes] = {}
    for path, name in fonts.items():
        address = THEME_FACE.fullmatch(str(path))
        if address is None:
            raise InputError(f"`{path}` is not the address of a face of the theme")
        data = _file(source, name).read_bytes()
        if hashlib.sha256(data).hexdigest() != address.group(1):
            raise InputError(f"`{name}` is not the face `{path}` names")
        faces[str(path)] = data
    return faces


async def check(source: Path, out: Path, libs: Path | None) -> Report:
    """What `source` asks, checked; the report is not written yet."""
    from .office import check_export
    from .page import PageInput, check_page

    report = Report()
    try:
        request = json.loads((source / REQUEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as unreadable:
        raise InputError(f"{REQUEST} could not be read: {unreadable}") from None
    if not isinstance(request, dict) or not (request.get("page") or request.get("exports")):
        raise InputError(f"{REQUEST} names neither a page nor an export")
    page = request.get("page")
    if page:
        documents = page.get("documents") or {}
        if set(documents) != {"light", "dark"}:
            raise InputError("a page is given as its light and its dark document")
        page_input = PageInput(
            origin=str(page.get("origin") or ""),
            headers={str(k): str(v) for k, v in (page.get("headers") or {}).items()},
            documents={mode: _file(source, documents[mode]).read_bytes() for mode in ("light", "dark")},
            libraries={**libraries(libs), **theme_faces(source, page.get("fonts"))},
        )
        if not page_input.origin.startswith(("https://", "http://")):
            raise InputError("a page is served from an origin")
        await check_page(page_input, out, report)
    exports: list[Any] = request.get("exports") or []
    with tempfile.TemporaryDirectory(prefix="render-check-") as work:
        for export in exports:
            format_ = export.get("format") if isinstance(export, dict) else None
            if format_ not in FORMATS:
                raise InputError(f"`{format_}` is not an Office format this check draws")
            check_export(
                _file(source, export.get("file")), cast(OfficeFormat, format_), Path(work), out, report
            )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tranibor-render-check", description=__doc__.splitlines()[0])
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--libs", type=Path, default=Path(os.environ.get("TRANIBOR_RENDER_CHECK_LIBS", IMAGE_LIBS))
    )
    args = parser.parse_args(argv)
    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ and IMAGE_BROWSERS.is_dir():
        # The image's own browser, without an environment variable the runner's other commands would inherit.
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(IMAGE_BROWSERS)
    try:
        report = asyncio.run(check(args.input, args.output, args.libs))
    except InputError as refused:
        Report(reason=str(refused)).write(args.output)
        print(str(refused), file=sys.stderr)
        return 2
    report.write(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
