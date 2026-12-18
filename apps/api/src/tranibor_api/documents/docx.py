# SPDX-License-Identifier: Apache-2.0
"""Blocks as a Word document: real styles (headings, lists, a table grid), so that the person restyles it."""

from __future__ import annotations

import io
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from .blocks import Block, Run, ink_on
from .template import open_template


def _write(paragraph: Any, runs: list[Run], *, bold: bool = False) -> None:
    for run in runs:
        written = paragraph.add_run(run.text)
        written.bold = True if bold or run.bold else None
        written.italic = True if run.italic else None
        if run.code:
            written.font.name = "Consolas"


def _list_style(block: Block) -> str:
    name = "List Bullet" if block.number is None else "List Number"
    depth = min(block.level, 2)
    return f"{name} {depth + 1}" if depth else name


def _styled(document: Any, name: str) -> str | None:
    """The style of this name, or None when a template has none: the paragraph keeps the normal style."""
    return name if name in document.styles else None


def _opened(template: bytes | None, accent: str) -> Any:
    """The document to write in: the library's plain one in the accent, or the organisation's own, emptied of
    its text, whose styles, margins, header and footer are left as they are."""
    if template is not None:
        document = open_template(template, ".docx", Document)
        body = document.element.body
        for element in list(body):
            if not element.tag.endswith("}sectPr"):
                body.remove(element)
        return document
    document = Document()
    document.styles["Normal"].font.name = "Calibri"
    document.styles["Normal"].font.size = Pt(11)
    for level in range(1, 4):
        document.styles[f"Heading {level}"].font.color.rgb = RGBColor.from_string(accent)
    return document


def _bullet(document: Any, block: Block) -> None:
    style = _styled(document, _list_style(block))
    if style is not None:
        _write(document.add_paragraph(style=style), block.runs)
    else:
        _hanging(document, "•", block)


def _hanging(document: Any, mark: str, block: Block) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.left_indent = Pt(18 * (block.level + 1))
    paragraph.paragraph_format.first_line_indent = Pt(-18)
    paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(18 * (block.level + 1)))
    _write(paragraph, [Run(f"{mark}\t"), *block.runs])


def write(blocks: list[Block], title: str, accent: str, template: bytes | None = None) -> bytes:
    document = _opened(template, accent)
    document.core_properties.title = title
    document.core_properties.author = ""
    document.core_properties.last_modified_by = ""
    document.core_properties.comments = ""
    # A template's table style is its design: only the plain document draws the header in the accent.
    add_blocks(document, blocks, None if template is not None else accent)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def add_blocks(document: Any, blocks: list[Block], table_accent: str | None) -> None:
    """The blocks, at the end of the document (a report's text is written by the same hand, S97-07); a table's
    header is drawn in `table_accent`, or left to the document's table style when it is `None`."""
    for block in blocks:
        if block.kind == "heading":
            style = _styled(document, f"Heading {block.level}")
            _write(document.add_paragraph(style=style), block.runs, bold=style is None)
        elif block.kind == "item" and block.number is not None:
            # The number is written, not left to Word: its numbered style goes on counting from one list to
            # next, and the text may refer to "point 2".
            _hanging(document, f"{block.number}.", block)
        elif block.kind == "item":
            _bullet(document, block)
        elif block.kind == "quote":
            _write(document.add_paragraph(style=_styled(document, "Intense Quote")), block.runs)
        elif block.kind == "table":
            _table(document, block, table_accent)
        else:
            _write(document.add_paragraph(), block.runs)


def _shade(cell: Any, colour: str) -> None:
    """The cell's background, as Word stores it: a `w:shd` in the cell's properties."""
    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:color"), "auto")
    shading.set(qn("w:fill"), colour)
    cell._tc.get_or_add_tcPr().append(shading)


def _table(document: Any, block: Block, accent: str | None) -> None:
    columns = max((len(row) for row in block.rows), default=0)
    if not columns:
        return
    table = document.add_table(rows=0, cols=columns, style=_styled(document, "Table Grid"))
    for index, row in enumerate(block.rows):
        cells = table.add_row().cells
        for cell, runs in zip(cells, row, strict=False):
            _write(cell.paragraphs[0], runs, bold=index == 0)
            if index == 0 and accent is not None:
                # The header in the accent, its text in the ink that reads on it, as in the deck and workbook.
                _shade(cell, accent)
                for written in cell.paragraphs[0].runs:
                    written.font.color.rgb = RGBColor.from_string(ink_on(accent))
    document.add_paragraph()
