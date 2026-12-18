# SPDX-License-Identifier: Apache-2.0
"""The files Ask writes, from Markdown (ADR 0293): what is in the deck, the document and the workbook."""

from __future__ import annotations

import io
from typing import Any

import pytest
from docx import Document
from docx.oxml.ns import qn
from openpyxl import load_workbook
from pptx import Presentation
from pptx.util import Emu
from tranibor_api.documents.errors import DocumentError
from tranibor_api.documents.render import render, render_in_child

ACCENT = "0F766E"
DECK = """# Northwind

Who we are

# What we do

- Trade **spices**
- Ship them
  - by sea

> Say hello to the [harbour](https://harbour.test/x) team.

# Figures

| Year | Revenue |
|---|---|
| 2025 | 12 |
| 2026 | =1+1 |
"""


def _deck(markdown: str) -> Presentation:
    return Presentation(io.BytesIO(render(markdown, ".pptx", "Deck", ACCENT)))


def _texts(slide: Any) -> str:
    return "\n".join(s.text_frame.text for s in slide.shapes if s.has_text_frame)


def test_a_deck_has_one_slide_per_heading_a_table_and_the_speaker_notes() -> None:
    slides = list(_deck(DECK).slides)
    assert [s.shapes.title.text_frame.text for s in slides] == ["Northwind", "What we do", "Figures"]
    assert "Who we are" in _texts(slides[0])
    assert "Trade spices" in _texts(slides[1])
    assert "harbour" not in _texts(slides[1])
    # A link shows where it goes: the file travels further than the discussion.
    assert "harbour (https://harbour.test/x)" in slides[1].notes_slide.notes_text_frame.text
    (table,) = [s.table for s in slides[2].shapes if s.has_table]
    assert [c.text for c in table.rows[0].cells] == ["Year", "Revenue"]


def test_a_deck_never_lets_a_slide_overflow_its_list() -> None:
    long = "# Steps\n\n" + "\n".join(f"- Step {i} " + "word " * 12 for i in range(40))
    slides = list(_deck(long).slides)
    assert len(slides) > 1, "forty long bullets do not hold on one slide"
    said = "\n".join(_texts(s) for s in slides)
    assert all(f"Step {i} " in said for i in range(40)), "no bullet is lost"


def test_every_shape_of_a_deck_is_on_its_slide() -> None:
    rows = "\n".join(f"| {i} | " + "long cell " * 10 + "|" for i in range(40))
    deck = _deck(f"{DECK}\n# Long\n\n| A | B |\n|---|---|\n{rows}\n")
    for slide in deck.slides:
        for shape in slide.shapes:
            assert Emu(0) <= shape.top and shape.top + shape.height <= deck.slide_height, shape.name
            assert Emu(0) <= shape.left and shape.left + shape.width <= deck.slide_width, shape.name


def test_a_deck_of_too_many_slides_is_refused_with_a_sentence() -> None:
    with pytest.raises(DocumentError, match="slides"):
        render("\n\n".join(f"# S{i}\n\ntext" for i in range(200)), ".pptx", "Deck", ACCENT)


def test_a_document_keeps_headings_lists_tables_and_shows_addresses() -> None:
    data = render(DECK + "\n## Next\n\n1. one\n2. two\n\n```\ncode\n```\n", ".docx", "Doc", ACCENT)
    document = Document(io.BytesIO(data))
    by_style = {(p.style.name, p.text) for p in document.paragraphs}
    assert any(style.startswith(("Heading", "Title")) and text == "Northwind" for style, text in by_style)
    assert any("List" in style and text == "Trade spices" for style, text in by_style)
    assert any("harbour (https://harbour.test/x)" in text for _, text in by_style)
    assert document.tables[0].cell(2, 1).text == "=1+1"


def test_a_workbook_holds_values_never_formulas() -> None:
    evil = (
        '# Sales\n\n| Who | Amount |\n|---|---|\n| A | 12 |\n| B | 1.5 |\n| C | =HYPERLINK("http://x") |\n'
        "| 007 | @SUM(1) |\n\n# Sales\n\n| X |\n|---|\n| y |\n"
    )
    book = load_workbook(io.BytesIO(render(evil, ".xlsx", "Book", ACCENT)))
    assert len(book.sheetnames) == 2 == len({n.lower() for n in book.sheetnames})
    sheet = book.worksheets[0]
    assert sheet["B2"].value == 12 and sheet["B3"].value == 1.5
    assert sheet["A5"].value == "007", "a code keeps its zeros"
    for sheet in book.worksheets:
        assert all(cell.data_type != "f" for row in sheet.iter_rows() for cell in row)
    assert book.worksheets[0]["B4"].value.startswith("=HYPERLINK")


def test_a_workbook_without_a_table_is_refused() -> None:
    with pytest.raises(DocumentError, match="table"):
        render("# Nothing\n\nprose", ".xlsx", "Book", ACCENT)


@pytest.mark.parametrize("extension", [".pptx", ".docx", ".xlsx"])
def test_what_an_office_file_cannot_hold_is_left_out(extension: str) -> None:
    text = "# T\x0b\x01\n\n<script>alert(1)</script>\n\n![logo](http://x/y.png)\n\n| a\x02 |\n|---|\n| b￾ |\n"
    assert render(text, extension, "T\x01", ACCENT)[:2] == b"PK"


async def test_the_child_process_gives_the_file_or_one_sentence() -> None:
    data = await render_in_child(DECK, ".pptx", title="Deck", accent=ACCENT, timeout_s=60)
    assert len(Presentation(io.BytesIO(data)).slides) == 3
    assert await render_in_child("# é\n", ".md", title="x", accent=ACCENT, timeout_s=60) == "# é\n".encode()
    with pytest.raises(DocumentError) as refused:
        await render_in_child("prose", ".xlsx", title="Book", accent=ACCENT, timeout_s=60)
    assert "Traceback" not in str(refused.value) and "table" in str(refused.value)
    with pytest.raises(DocumentError, match="writing the file"):
        await render_in_child(DECK, ".pptx", title="Deck", accent=ACCENT, timeout_s=0.01)


@pytest.mark.parametrize(("accent", "ink"), [("0F766E", "FFFFFF"), ("FDE047", "1F2328")])
def test_a_tables_header_reads_on_the_accent_pale_or_deep(accent: str, ink: str) -> None:
    table = "# T\n\n| Year |\n|---|\n| 2025 |\n"
    (slide,) = Presentation(io.BytesIO(render(table, ".pptx", "T", accent))).slides
    (grid,) = [s.table for s in slide.shapes if s.has_table]
    assert str(grid.cell(0, 0).text_frame.paragraphs[0].runs[0].font.color.rgb) == ink
    sheet = load_workbook(io.BytesIO(render(table, ".xlsx", "T", accent))).worksheets[0]
    assert sheet["A1"].font.color.rgb.endswith(ink)
    (grid,) = Document(io.BytesIO(render(table, ".docx", "T", accent))).tables
    header, body = grid.cell(0, 0), grid.cell(1, 0)
    assert header._tc.tcPr.find(qn("w:shd")).get(qn("w:fill")) == accent
    assert str(header.paragraphs[0].runs[0].font.color.rgb) == ink
    assert body._tc.tcPr is None or body._tc.tcPr.find(qn("w:shd")) is None
