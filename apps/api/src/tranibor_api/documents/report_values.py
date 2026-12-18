# SPDX-License-Identifier: Apache-2.0
"""What the three report writers share: a value as it is read, and a table as its cells (S97-07, ADR 0309 §2).

Every value comes from `tranibor_core.report.resolve_report`; nothing here computes a figure. A number is
written with its thousands separator, rounded half up to its decimals, followed by its unit; a percent is the
value times a hundred followed by ` %`; a null is a dash. The deck and the document write these texts, the
workbook writes the values themselves.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from tranibor_contracts.report import MeasureValue, Report, ReportFigure
from tranibor_core.report import ResolvedChart, ResolvedColumn, ResolvedTable
from tranibor_core.report.resolve import Value

#: What a null is written as.
NONE = "—"
#: The minus sign of a negative figure, as typeset.
MINUS = "−"


def decimals_of(value: Decimal, form: str, decimals: int | None) -> int:
    """The decimals a value is written with: its own, else none for a whole number and two for the rest (one
    for a percent)."""
    if decimals is not None:
        return decimals
    if form == "integer":
        return 0
    if form == "percent":
        return 1
    return 0 if value == value.to_integral_value() else 2


def shown(value: Value, form: str = "number", decimals: int | None = None, unit: str | None = None) -> str:
    """A value as a person reads it: `121,450 EUR`, `30.6 %`, `−45 kEUR`, `Yes`, `—`."""
    if value is None:
        return NONE
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, str):
        return value
    scaled = value * 100 if form == "percent" else value
    places = decimals_of(value, form, decimals)
    rounded = scaled.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    text = f"{abs(rounded):,.{places}f}"
    if rounded < 0:
        text = MINUS + text
    if form == "percent":
        return f"{text} %"
    return f"{text} {unit}" if unit else text


def excel_format(form: str, decimals: int | None, values: Sequence[Decimal | None] = ()) -> str:
    """The number format of a chart's or a sheet's cells: what `shown` writes, without the unit."""
    if form == "percent":
        places = 1 if decimals is None else decimals
        return "0" + ("." + "0" * places if places else "") + "%"
    if form == "integer":
        places = 0
    elif decimals is not None:
        places = decimals
    else:
        whole = all(v is None or v == v.to_integral_value() for v in values)
        places = 0 if whole else 2
    return "#,##0" + ("." + "0" * places if places else "")


def headed(label: str, unit: str | None) -> str:
    """A column's header: its label and, when it has one, its unit."""
    return f"{label} ({unit})" if unit else label


def figure_form(report: Report, dataset: str, figure: ReportFigure) -> str:
    """The format a figure of a table is written in: its own, else its measure's, else a count's or a number's
    (as `resolve_report` describes a figure)."""
    if figure.format is not None:
        return figure.format
    value = figure.value
    if isinstance(value, MeasureValue):
        found = next(d for d in report.datasets if d.name == dataset)
        measure = next(m for m in found.measures if m.name == value.measure)
        return measure.format or "number"
    if getattr(value, "aggregate", None) == "count":
        return "integer"
    return "number"


@dataclass(frozen=True)
class Grid:
    """A table as the deck and the document draw it: its header, its rows and its total row as texts, and
    which columns hold numbers (aligned right)."""

    title: str | None
    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    totals: tuple[str, ...] | None
    numeric: tuple[bool, ...]

    def part(self, start: int, stop: int, *, last: bool) -> Grid:
        """Rows `start` to `stop`, the header said again, the total row only on the last part."""
        title = self.title
        if start and title and not title.endswith(" (continued)"):
            title = f"{title} (continued)"
        return Grid(title, self.header, self.rows[start:stop], self.totals if last else None, self.numeric)


def _cell(value: Value, column: ResolvedColumn, form: str = "number", decimals: int | None = None) -> str:
    if column.type == "integer" and form == "number":
        form = "integer"
    return shown(value, form, decimals)


def table_grid(report: Report, table: ResolvedTable) -> Grid:
    """A resolved table's cells as texts: a grouped table's values in their figure's format, its total row's
    first cell `Total`."""
    block = table.block
    forms: list[tuple[str, int | None]] = [("number", None)] * len(table.columns)
    if block.values is not None:
        forms = [("number", None)] + [
            (figure_form(report, block.dataset, f), f.decimals) for f in block.values
        ]
    header = tuple(headed(c.label, c.unit) for c in table.columns)
    numeric = tuple(c.type in ("number", "integer") for c in table.columns)
    rows = tuple(
        tuple(_cell(v, c, *forms[i]) for i, (v, c) in enumerate(zip(row, table.columns, strict=True)))
        for row in table.rows
    )
    totals = None
    if table.totals is not None:
        totals = tuple(
            "Total" if i == 0 else _cell(v, c, *forms[i])
            for i, (v, c) in enumerate(zip(table.totals, table.columns, strict=True))
        )
    return Grid(block.title, header, rows, totals, numeric)


def category(value: Value) -> str:
    """A chart's category as its label: a text as it is, a number as it reads, a null as `(none)`."""
    return "(none)" if value is None else shown(value)


def chart_grid(chart: ResolvedChart) -> Grid:
    """A chart as the table of its values: one row per category, one column per series; a scatter's points."""
    block = chart.block
    title = block.title or "Chart"
    if block.kind == "scatter":
        assert block.y is not None
        header: tuple[str, ...] = (headed(chart.x.label, chart.x.unit), block.y)
        rows: tuple[tuple[str, ...], ...] = tuple((shown(x), shown(y)) for x, y in chart.points)
        return Grid(title, header, rows, None, (True, True))
    header = (headed(chart.x.label, chart.x.unit), *(headed(s.label, s.unit) for s in chart.series))
    rows = tuple(
        (category(key), *(shown(s.values[i], s.format, s.decimals) for s in chart.series))
        for i, key in enumerate(chart.categories)
    )
    numeric = (chart.x.type in ("number", "integer"), *(True for _ in chart.series))
    return Grid(title, header, rows, None, numeric)
