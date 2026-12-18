# SPDX-License-Identifier: Apache-2.0
"""The tables of the Markdown as a workbook: one sheet per table, named after the heading above it.

A cell is a value, never a formula: what the assistant read may hold `=WEBSERVICE(…)`, and a spreadsheet runs
a formula where a document only shows it. A plain number is a number; anything a conversion could damage (a
leading zero, a long identifier, a unit, a comma) stays the text it was.
"""

from __future__ import annotations

import io
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .blocks import Block, ink_on, plain
from .errors import DocumentError

_NUMBER = re.compile(r"-?(0|[1-9]\d{0,14})(\.\d{1,10})?")
_FORBIDDEN = re.compile(r"[\[\]:*?/\\]")
_WIDEST = 60


def _value(text: str) -> int | float | str:
    text = text.strip()
    if not _NUMBER.fullmatch(text):
        return text
    return float(text) if "." in text else int(text)


def _sheet_name(wanted: str, taken: set[str]) -> str:
    base = _FORBIDDEN.sub(" ", wanted).strip().strip("'")[:31].strip() or "Sheet"
    name, n = base, 1
    while name.lower() in taken:
        n += 1
        name = f"{base[: 31 - len(str(n)) - 1]} {n}"
    taken.add(name.lower())
    return name


def _set(cell: Any, value: int | float | str) -> None:
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"  # never the formula openpyxl makes of a text that starts with `=`
        if value[:1] in "=+-@":
            cell.quotePrefix = True


def write(blocks: list[Block], title: str, accent: str) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    workbook.properties.title = title
    workbook.properties.creator = ""
    taken: set[str] = set()
    heading = title
    for block in blocks:
        if block.kind == "heading":
            heading = block.text
        if block.kind != "table":
            continue
        sheet = workbook.create_sheet(_sheet_name(heading, taken))
        widths: dict[int, int] = {}
        for r, row in enumerate(block.rows, start=1):
            for c, runs in enumerate(row, start=1):
                cell = sheet.cell(row=r, column=c)
                text = plain(runs)
                _set(cell, text if r == 1 else _value(text))
                widths[c] = max(widths.get(c, 0), *(len(line) for line in text.split("\n")))
                cell.alignment = Alignment(vertical="top", wrap_text=len(text) > _WIDEST)
                if r == 1:
                    cell.font = Font(bold=True, color=ink_on(accent))
                    cell.fill = PatternFill("solid", fgColor=accent)
        for c, width in widths.items():
            sheet.column_dimensions[get_column_letter(c)].width = min(_WIDEST, width + 3)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    if not workbook.sheetnames:
        raise DocumentError("a workbook needs at least one Markdown table: each table is a sheet")
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()
