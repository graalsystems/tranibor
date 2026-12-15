# SPDX-License-Identifier: Apache-2.0
"""Blocks as a Word document: real styles (headings, lists, a table grid), so that the person restyles it."""

from __future__ import annotations

import io
from typing import Any

from docx import Document
from docx.shared import Pt, RGBColor

from .blocks import Block, Run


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


def write(blocks: list[Block], title: str, accent: str) -> bytes:
    document = Document()
    document.core_properties.title = title
    document.core_properties.author = ""
    document.core_properties.comments = ""
    document.styles["Normal"].font.name = "Calibri"
    document.styles["Normal"].font.size = Pt(11)
    for level in range(1, 4):
        document.styles[f"Heading {level}"].font.color.rgb = RGBColor.from_string(accent)
    for block in blocks:
        if block.kind == "heading":
            _write(document.add_heading(level=block.level), block.runs)
        elif block.kind == "item" and block.number is not None:
            # The number is written, not left to Word: its numbered style goes on counting from one list to
            # next, and the text may refer to "point 2".
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.left_indent = Pt(18 * (block.level + 1))
            paragraph.paragraph_format.first_line_indent = Pt(-18)
            paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(18 * (block.level + 1)))
            _write(paragraph, [Run(f"{block.number}.\t"), *block.runs])
        elif block.kind == "item":
            _write(document.add_paragraph(style=_list_style(block)), block.runs)
        elif block.kind == "quote":
            _write(document.add_paragraph(style="Intense Quote"), block.runs)
        elif block.kind == "table":
            _table(document, block)
        else:
            _write(document.add_paragraph(), block.runs)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _table(document: Any, block: Block) -> None:
    columns = max((len(row) for row in block.rows), default=0)
    if not columns:
        return
    table = document.add_table(rows=0, cols=columns, style="Table Grid")
    for index, row in enumerate(block.rows):
        cells = table.add_row().cells
        for cell, runs in zip(cells, row, strict=False):
            _write(cell.paragraphs[0], runs, bold=index == 0)
    document.add_paragraph()
