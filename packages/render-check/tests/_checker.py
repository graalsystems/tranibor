# SPDX-License-Identifier: Apache-2.0
"""What the checker's tests share: decks drawn with python-pptx, and pages served as the content host serves
them."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Final

from pptx import Presentation
from pptx.util import Inches

FIXTURES: Final = Path(__file__).parent / "fixtures"
#: The libraries the content host serves under `/libs/`: the job image copies the same directory.
LIBS: Final = Path(__file__).parents[3] / "apps/api/src/tranibor_api/content/libs"
ORIGIN: Final = "https://content.render-check.invalid"


def deck(*, overlap: bool, background: bool = True) -> bytes:
    """One slide with a title and a body box; the body box over the title when `overlap`, and a picture that
    covers the whole slide behind them when `background`."""
    from PIL import Image as Picture

    made = Presentation()
    slide = made.slides.add_slide(made.slide_layouts[6])
    if background:
        png = io.BytesIO()
        Picture.new("RGB", (16, 9), (240, 236, 228)).save(png, format="PNG")
        png.seek(0)
        slide.shapes.add_picture(png, 0, 0, made.slide_width, made.slide_height).name = "Backdrop"
    title = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(1.5))
    title.name = "Title"
    title.text_frame.text = "Northwind bakery, the year in bread"
    top = Inches(1.6) if overlap else Inches(3)
    body = slide.shapes.add_textbox(Inches(1), top, Inches(6), Inches(2))
    body.name = "Body"
    body.text_frame.text = "Twelve thousand loaves, seven thousand cakes"
    out = io.BytesIO()
    made.save(out)
    return out.getvalue()


def page_input(directory: Path, page: Path) -> Path:
    """`page` as the content host serves it in both modes, with its headers, written as the runner writes the
    checker's input."""
    from tranibor_api.content import headers, look
    from tranibor_api.theme import DEFAULT_THEME

    directory.mkdir(parents=True, exist_ok=True)
    data = page.read_bytes()
    documents = {}
    for mode in ("light", "dark"):
        (directory / f"{mode}.html").write_bytes(look.dressed(data, look.style(DEFAULT_THEME, mode)))
        documents[mode] = f"{mode}.html"
    request = {
        "page": {"origin": ORIGIN, "headers": headers.page_headers(ORIGIN, ORIGIN), "documents": documents}
    }
    (directory / "request.json").write_text(json.dumps(request), encoding="utf-8")
    return directory
