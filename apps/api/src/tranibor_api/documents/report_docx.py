# SPDX-License-Identifier: Apache-2.0
"""A report as a Word document (S97-07), in the plain design or the organisation's template (`docx._opened`).

Headings are Word's headings and a text block is Markdown written as `docx` writes it, so the person restyles
the document. A row of figures is a small table, labels above values. A chart is the table of its values,
under its title: Word has native charts, python-docx does not write them, and the deck and the workbook carry
the chart and its data. A table has its total row in bold. A callout is a shaded box with its title. A
timeline is a list of dated lines. Columns, side by side on a slide, follow one another here. A divider is a
rule under an empty paragraph.
"""

from __future__ import annotations

import io
from typing import Any

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from tranibor_core.report import (
    ResolvedChart,
    ResolvedColumns,
    ResolvedFigures,
    ResolvedReport,
    ResolvedTable,
    ResolvedText,
    ResolvedTimeline,
)
from tranibor_core.report.resolve import ResolvedBlock

from .blocks import ink_on, parse, xml_safe
from .docx import _opened, _styled, add_blocks
from .report_values import Grid, chart_grid, shown, table_grid

#: A callout's fill and its title's colour, by tone.
TONES = {
    "info": ("EFF6FF", "1D4ED8"),
    "success": ("F0FDF4", "15803D"),
    "warning": ("FFFBEB", "B45309"),
    "danger": ("FEF2F2", "B91C1C"),
}


def _shade(cell: Any, fill: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:color"), "auto")
    shading.set(qn("w:fill"), fill)
    properties.append(shading)


def _run(
    paragraph: Any, text: str, *, bold: bool = False, size: int | None = None, ink: str | None = None
) -> None:
    run = paragraph.add_run(xml_safe(text))
    run.bold = True if bold else None
    if size is not None:
        run.font.size = Pt(size)
    if ink is not None:
        run.font.color.rgb = RGBColor.from_string(ink)


def _caption(document: Any, text: str | None) -> None:
    if text:
        _run(document.add_paragraph(), text, bold=True)


def _figures(document: Any, block: ResolvedFigures) -> None:
    table = document.add_table(rows=2, cols=len(block.items), style=_styled(document, "Table Grid"))
    for index, figure in enumerate(block.items):
        _run(table.cell(0, index).paragraphs[0], figure.label, size=9, ink="57606A")
        value = shown(figure.value, figure.format, figure.decimals, figure.unit)
        _run(table.cell(1, index).paragraphs[0], value, bold=True, size=16)
    document.add_paragraph()


def _grid(document: Any, grid: Grid, accent: str) -> None:
    _caption(document, grid.title)
    table = document.add_table(rows=0, cols=len(grid.header), style=_styled(document, "Table Grid"))
    lines = [grid.header, *grid.rows, *([grid.totals] if grid.totals is not None else [])]
    last = len(lines) - 1
    for r, line in enumerate(lines):
        cells = table.add_row().cells
        for c, (cell, text) in enumerate(zip(cells, line, strict=True)):
            paragraph = cell.paragraphs[0]
            if c and grid.numeric[c]:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            total = grid.totals is not None and r == last
            _run(paragraph, text, bold=r == 0 or total, ink=ink_on(accent) if r == 0 else None)
            if r == 0:
                _shade(cell, accent)
            elif total:
                _shade(cell, "F4F5F7")
    document.add_paragraph()


def _callout(document: Any, tone: str, title: str | None, markdown: str) -> None:
    fill, ink = TONES.get(tone, TONES["info"])
    table = document.add_table(rows=1, cols=1)
    cell = table.cell(0, 0)
    _shade(cell, fill)
    first = cell.paragraphs[0]
    if title:
        _run(first, title, bold=True, ink=ink)
    for index, block in enumerate(parse(markdown)):
        paragraph = first if index == 0 and not title else cell.add_paragraph()
        _run(paragraph, block.text)
    document.add_paragraph()


def _timeline(document: Any, block: ResolvedTimeline) -> None:
    for entry in block.entries:
        paragraph = document.add_paragraph()
        _run(paragraph, f"{shown(entry.date)}  ", bold=True)
        _run(paragraph, shown(entry.title))
        if entry.text is not None:
            _run(paragraph, f" — {shown(entry.text)}")


def _divider(document: Any) -> None:
    paragraph = document.add_paragraph()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for key, value in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "C9CED6")):
        bottom.set(qn(key), value)
    borders.append(bottom)
    paragraph._p.get_or_add_pPr().append(borders)


def _block(document: Any, report: ResolvedReport, block: ResolvedBlock, accent: str) -> None:
    if isinstance(block, ResolvedFigures):
        _figures(document, block)
    elif isinstance(block, ResolvedChart):
        _grid(document, chart_grid(block), accent)
    elif isinstance(block, ResolvedTable):
        _grid(document, table_grid(report.report, block), accent)
    elif isinstance(block, ResolvedTimeline):
        _timeline(document, block)
    elif isinstance(block, ResolvedColumns):
        for column in block.columns:
            for inner in column:
                _block(document, report, inner, accent)
    else:
        _text(document, block, accent)


def _text(document: Any, resolved: ResolvedText, accent: str) -> None:
    block = resolved.block
    if block.type == "heading":
        style = _styled(document, f"Heading {block.level}")
        paragraph = document.add_paragraph(style=style)
        _run(paragraph, block.text, bold=style is None)
    elif block.type == "text":
        # The report's own grids are drawn in the accent, so are the tables its text writes.
        add_blocks(document, parse(block.markdown), accent)
    elif block.type == "callout":
        _callout(document, block.tone, block.title, block.markdown)
    else:
        _divider(document)


def write(report: ResolvedReport, accent: str, template: bytes | None = None) -> bytes:
    document = _opened(template, accent)
    title = xml_safe(report.report.title)
    document.core_properties.title = title
    document.core_properties.author = ""
    document.core_properties.last_modified_by = ""
    document.core_properties.comments = ""
    for block in report.blocks:
        _block(document, report, block, accent)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()
