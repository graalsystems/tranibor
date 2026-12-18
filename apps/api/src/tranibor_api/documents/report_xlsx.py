# SPDX-License-Identifier: Apache-2.0
"""A report as a workbook (S97-07): a first sheet of what the report says, then one sheet per dataset.

The first sheet, `Report`, holds the title, the parameters the person stated and every figure of the report
(those of a row of figures, wherever it is), each a value with its unit and its number format. A dataset's
sheet holds its columns, computed ones included, and one row per row: a number is a number, a date a date, a
boolean a boolean, and the unit is in the header. Every cell is a value: no formula anywhere, as ADR 0293 §3
says, and a text that starts with `=` stays text (`xlsx._set`).
"""

from __future__ import annotations

import datetime
import io
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from tranibor_core.report import ResolvedColumns, ResolvedDataset, ResolvedFigures, ResolvedReport
from tranibor_core.report.resolve import ResolvedBlock, Value

from .blocks import ink_on, xml_safe
from .report_values import excel_format, headed
from .xlsx import _set, _sheet_name

_WIDEST = 60
_DATE_FORMATS = {4: "yyyy", 7: "yyyy-mm", 10: "yyyy-mm-dd"}


def _number(value: Decimal) -> int | float:
    return int(value) if value == value.to_integral_value() else float(value)


def _date(text: str) -> datetime.date | None:
    """A date of the report (`YYYY`, `YYYY-MM` or `YYYY-MM-DD`, checked) as a date; None for one that does
    not exist (`2026-02-31`), which stays the text it was."""
    parts = [int(p) for p in text.split("-")] + [1, 1]
    try:
        return datetime.date(parts[0], parts[1], parts[2])
    except ValueError:
        return None


def _put(cell: Any, value: Value, column_type: str = "number", number_format: str | None = None) -> None:
    if value is None:
        return
    if isinstance(value, bool):
        cell.value = value
    elif isinstance(value, Decimal):
        cell.value = _number(value)
        if number_format is not None:
            cell.number_format = number_format
    elif column_type == "date" and (day := _date(value)) is not None:
        cell.value = day
        cell.number_format = _DATE_FORMATS.get(len(value), "yyyy-mm-dd")
    else:
        _set(cell, xml_safe(value))


def _header(sheet: Any, row: int, texts: list[str], accent: str) -> None:
    for c, text in enumerate(texts, start=1):
        cell = sheet.cell(row=row, column=c)
        _set(cell, xml_safe(text))
        cell.font = Font(bold=True, color=ink_on(accent))
        cell.fill = PatternFill("solid", fgColor=accent)


def _widths(sheet: Any) -> None:
    widths: dict[int, int] = {}
    for row in sheet.iter_rows():
        for cell in row:
            if cell.value is not None:
                widths[cell.column] = max(widths.get(cell.column, 0), len(str(cell.value)))
    for c, width in widths.items():
        sheet.column_dimensions[get_column_letter(c)].width = min(_WIDEST, width + 3)


def _figures(blocks: tuple[ResolvedBlock, ...]) -> list[tuple[str, ResolvedFigures]]:
    """Every row of figures with its dataset, those inside columns included, in the report's order."""
    found: list[tuple[str, ResolvedFigures]] = []
    for block in blocks:
        if isinstance(block, ResolvedFigures):
            found.append((block.block.dataset, block))
        elif isinstance(block, ResolvedColumns):
            for column in block.columns:
                found.extend(_figures(column))
    return found


def _summary(sheet: Any, report: ResolvedReport, accent: str, sheets: dict[str, str]) -> None:
    sheet.cell(row=1, column=1).value = xml_safe(report.report.title)
    sheet.cell(row=1, column=1).font = Font(bold=True, size=14)
    row = 3
    if report.report.parameters:
        _header(sheet, row, ["Parameter", "Value", "Unit", "Name"], accent)
        for parameter in report.report.parameters:
            row += 1
            _set(sheet.cell(row=row, column=1), xml_safe(parameter.label))
            _put(sheet.cell(row=row, column=2), Decimal(str(parameter.value)))
            if parameter.unit:
                _set(sheet.cell(row=row, column=3), parameter.unit)
            _set(sheet.cell(row=row, column=4), parameter.name)
        row += 2
    figures = _figures(report.blocks)
    if figures:
        _header(sheet, row, ["Figure", "Value", "Unit", "Dataset"], accent)
        for named, block in figures:
            for figure in block.items:
                row += 1
                _set(sheet.cell(row=row, column=1), xml_safe(figure.label))
                values = [figure.value] if figure.value is not None else []
                shape = excel_format(figure.format, figure.decimals, values)
                _put(sheet.cell(row=row, column=2), figure.value, number_format=shape)
                if figure.unit and figure.format != "percent":
                    _set(sheet.cell(row=row, column=3), figure.unit)
                _set(sheet.cell(row=row, column=4), sheets.get(named, named))
        row += 2
    _header(sheet, row, ["Dataset", "Sheet", "Rows"], accent)
    for dataset in report.datasets.values():
        row += 1
        _set(sheet.cell(row=row, column=1), dataset.name)
        _set(sheet.cell(row=row, column=2), sheets[dataset.name])
        sheet.cell(row=row, column=3).value = len(dataset.rows)
    _widths(sheet)


def _dataset(sheet: Any, dataset: ResolvedDataset, accent: str) -> None:
    columns = dataset.columns
    _header(sheet, 1, [headed(c.label, c.unit) for c in columns], accent)
    formats = {
        c.name: excel_format(
            "integer" if c.type == "integer" else "number",
            None,
            [v for v in (r.get(c.name) for r in dataset.rows) if isinstance(v, Decimal)],
        )
        for c in columns
    }
    for r, row in enumerate(dataset.rows, start=2):
        for c, column in enumerate(columns, start=1):
            _put(sheet.cell(row=r, column=c), row.get(column.name), column.type, formats[column.name])
    _widths(sheet)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def write(report: ResolvedReport, accent: str) -> bytes:
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Report"
    workbook.properties.title = xml_safe(report.report.title)
    workbook.properties.creator = ""
    taken = {"report"}
    by_dataset = {d.name: d for d in report.report.datasets}
    sheets: dict[str, str] = {}
    for name, dataset in report.datasets.items():
        sheets[name] = _sheet_name(by_dataset[name].label or name, taken)
        _dataset(workbook.create_sheet(sheets[name]), dataset, accent)
    _summary(summary, report, accent, sheets)
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()
