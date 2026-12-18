# SPDX-License-Identifier: Apache-2.0
"""An Office export drawn as a reader's program would draw it: LibreOffice makes a PDF, Poppler its images.

Its first pages become the check's images (ADR 0309 §6: three). A deck's overlapping shapes are read from its
own geometry (`overlap.py`). A program that is missing, fails or takes too long is a finding, `render_failed`:
an export nobody could draw is not one that passed.

Both programs run as child processes with a timeout, with a home of their own in the check's directory (a
LibreOffice profile is written there) and the environment cut to what they need.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Final

from . import overlap
from .findings import IMAGES_DIR, Finding, Image, OfficeFormat, Report

#: How long LibreOffice may take to draw one file, and Poppler its pages.
CONVERT_S: Final = 90.0
DRAW_S: Final = 30.0
#: The resolution of a page's image: enough to see a layout, small enough to keep.
DPI: Final = 48
#: LibreOffice with no window, no profile restored and no lock file: a PDF and nothing else.
CONVERT: Final = ("--headless", "--norestore", "--nolockcheck", "--convert-to", "pdf")


def _environment(home: Path) -> dict[str, str]:
    return {
        "HOME": str(home),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "TMPDIR": str(home),
    }


def _png_size(path: Path) -> tuple[int, int]:
    """Width and height from a PNG's header; (0, 0) when it is not one."""
    head = path.read_bytes()[:24]
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return 0, 0
    width, height = struct.unpack(">II", head[16:24])
    return int(width), int(height)


def _failed(format_: OfficeFormat, message: str) -> Finding:
    return Finding(kind="render_failed", message=message, format=format_)


def draw(source: Path, format_: OfficeFormat, work: Path, out: Path, report: Report) -> None:
    """`source` to a PDF, then its first pages to images, kept while the report has room for them."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdftoppm = shutil.which("pdftoppm")
    if soffice is None or pdftoppm is None:
        missing = "LibreOffice" if soffice is None else "Poppler"
        report.add(_failed(format_, f"The {format_} export was not drawn: {missing} is not installed here"))
        return
    home = work / f"home-{format_}"
    home.mkdir(parents=True, exist_ok=True)
    converted = work / f"pdf-{format_}"
    converted.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(  # noqa: S603 - a fixed program, the file's path as one argument
            [soffice, *CONVERT, "--outdir", str(converted), str(source)],
            env=_environment(home),
            cwd=work,
            capture_output=True,
            timeout=CONVERT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        report.add(_failed(format_, f"LibreOffice did not draw the {format_} export in {CONVERT_S:g} s"))
        return
    pdf = converted / f"{source.stem}.pdf"
    if not pdf.is_file():
        report.add(_failed(format_, f"LibreOffice could not draw the {format_} export"))
        return
    images = out / IMAGES_DIR
    images.mkdir(parents=True, exist_ok=True)
    room = 3 - len(report.images)
    if room <= 0:
        return
    prefix = images / f"{format_}"
    try:
        subprocess.run(  # noqa: S603 - a fixed program and fixed arguments
            [pdftoppm, "-png", "-r", str(DPI), "-f", "1", "-l", str(room), str(pdf), str(prefix)],
            env=_environment(home),
            capture_output=True,
            timeout=DRAW_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        report.add(_failed(format_, f"Poppler did not draw the {format_} export's pages in {DRAW_S:g} s"))
        return
    drawn = sorted(images.glob(f"{format_}-*.png"))
    if not drawn:
        report.add(_failed(format_, f"Poppler drew no page of the {format_} export"))
        return
    for number, path in enumerate(drawn, start=1):
        width, height = _png_size(path)
        report.keep(Image.of(path, width, height, slide=number, format=format_))


def check_export(source: Path, format_: OfficeFormat, work: Path, out: Path, report: Report) -> None:
    """One export: its overlaps when it is a deck, then its images."""
    if format_ == "pptx":
        try:
            for finding in overlap.findings(source.read_bytes()):
                report.add(finding)
        except Exception as unreadable:  # a deck python-pptx cannot open is one nobody should receive
            report.add(_failed(format_, f"The deck could not be read: {str(unreadable)[:200]}"))
    draw(source, format_, work, out, report)


__all__ = ["CONVERT_S", "DPI", "DRAW_S", "check_export", "draw"]
