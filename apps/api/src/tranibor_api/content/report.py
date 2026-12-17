# SPDX-License-Identifier: Apache-2.0
"""The page that draws a report (S97-06, ADR 0309 §2 and §3): the platform's own, a `report` artifact its
data.

A report is JSON a model wrote: typed blocks over named datasets. The model never writes the page. This module
reads the report, has `tranibor_core.report.resolve_report` compute every figure, and writes a document of
three parts, all of them the platform's:

1. the resolved report as INERT data, `<script type="application/json" id="report-data">`, with `<`, `>`
   and `&` escaped so that no HTML parser ends the element early: what it holds is never markup, and a
   `script` of that type is never run;
2. the renderer, `/libs/report-<version>.js`, a script of the closed list of `/libs/` built from
   `apps/web/page-report/` by `pnpm page:kit` (`libraries.REPORT`), which writes every text of the report
   as a text node, draws its charts as SVG and calls neither `eval` nor any HTML sink;
3. nothing else: no script of the page's own, so its policy (`headers.report_headers`) names the renderer's
   file in `script-src` and no `'unsafe-inline'`.

Every figure is the platform's: the data holds, for each value, its exact decimal (`value`, for the geometry
of a chart and the order of a table) and the text a person reads (`text`), written here once. So a figure is
the one `resolve_report` computed, in the page as in the exports (S97-07), and the renderer computes nothing
but where to draw it.

A number is written with its thousands separator, rounded half up to its decimals and followed by its unit; a
percent is the value times a hundred followed by ` %`; a null is a dash. A value that is a change (a
measure or a computed column whose expression is a difference, or a difference over something) carries its
sign: `+10,190 EUR`, `−45 kEUR`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal, localcontext
from html import escape
from typing import Any, Final

from tranibor_contracts.report import (
    AggregateValue,
    ChartBlock,
    ColumnsBlock,
    FiguresBlock,
    MeasureValue,
    Report,
    ReportFigure,
    TableBlock,
    TimelineBlock,
)
from tranibor_core.report import (
    ExpressionError,
    ReportRefusedError,
    ResolvedBlock,
    ResolvedChart,
    ResolvedColumn,
    ResolvedColumns,
    ResolvedFigures,
    ResolvedReport,
    ResolvedTable,
    ResolvedText,
    ResolvedTimeline,
    check_report,
    parse,
    resolve_report,
)
from tranibor_core.report.expression import Arithmetic, Node

from .libraries import REPORT, Library

#: The version of the data the renderer reads: another shape is another number, and the renderer refuses
#: one it does not know.
FORMAT: Final = 1
#: The most digits a value has before its decimal point; a larger one is refused (S97-06's security review).
DIGITS: Final = 24
#: What a null is written as.
NONE: Final = "—"
#: The minus sign of a negative figure, as typeset.
MINUS: Final = "−"
#: The word of a total row's first cell.
TOTAL: Final = "Total"

_Value = Decimal | str | bool | None


def renderer_of(libraries: Mapping[str, Library]) -> str:
    """The file the page loads: the first renderer listed. A manifest without one is an error of the build."""
    return next(file for file, library in libraries.items() if library.name == REPORT)


#: The most values one page computes and holds (S97-06's security review): a cell of a dataset, a cell or a
#: point a block draws, an aggregate over a row. The schema bounds a report's parts one by one, not what
#: they multiply to: a union of eight datasets tabled by two hundred blocks of sixty-four columns is a few
#: kilobytes that would resolve to gigabytes. A report of 5,000 rows of ten columns, tabled and charted,
#: weighs about 150,000.
MAX_VALUES: Final = 250_000


def weight(report: Report) -> int:
    """An upper bound of the values `resolve_report` computes for a checked report, counted before it does:
    every row of a dataset is counted for each block that reads it."""
    rows: dict[str, int] = {}
    for dataset in sorted(report.datasets, key=lambda d: d.union is not None):  # unions after their sources
        rows[dataset.name] = (
            len(dataset.rows)
            if dataset.rows is not None
            else sum(rows.get(source, 0) for source in dataset.union or [])
        )
    total = sum(rows[d.name] * (len(d.columns) + len(d.computed)) for d in report.datasets)

    def drawn(block: object) -> int:
        if isinstance(block, ColumnsBlock):
            return sum(drawn(inner) for column in block.columns for inner in column)
        if isinstance(block, TableBlock):
            many = len(block.columns) if block.columns is not None else 2 + len(block.values or [])
            return rows.get(block.dataset, 0) * many
        if isinstance(block, ChartBlock):
            return rows.get(block.dataset, 0) * (2 if block.series is None else 1 + len(block.series))
        if isinstance(block, FiguresBlock):
            return rows.get(block.dataset, 0) * len(block.items)
        if isinstance(block, TimelineBlock):
            return rows.get(block.dataset, 0) * 3
        return 1

    return total + sum(drawn(block) for block in report.blocks)


def _not_json(constant: str) -> Any:
    raise ValueError(constant)


def read_report(data: bytes) -> ResolvedReport:
    """A stored revision, resolved; `ReportRefusedError` says why it cannot be drawn. The rows of a dataset
    kept in a file of a run are not read here: such a report is refused with the sentence that says so. One
    that would compute more than `MAX_VALUES` is refused before anything is computed."""
    try:
        # `NaN` and `Infinity` are not JSON, whatever Python's reader accepts.
        document = json.loads(data.decode("utf-8"), parse_constant=_not_json)
    except (UnicodeDecodeError, ValueError):
        raise ReportRefusedError(["The report is not JSON."]) from None
    if not isinstance(document, dict):
        raise ReportRefusedError(["A report is one JSON object."])
    report = check_report(document)
    heavy = weight(report)
    if heavy > MAX_VALUES:
        raise ReportRefusedError(
            [
                f"The report would compute about {heavy:,} values, more than the {MAX_VALUES:,} a page "
                "draws: show fewer rows or columns, or group them in a table or a chart."
            ]
        )
    return resolve_report(report)


# ── Values as a person reads them ──────────────────────────────────────────────────────────────────────


def _places(value: Decimal, form: str, decimals: int | None) -> int:
    if decimals is not None:
        return decimals
    if form == "integer":
        return 0
    if form == "percent":
        return 1
    return 0 if value == value.to_integral_value() else 2


def shown(
    value: _Value,
    form: str = "number",
    decimals: int | None = None,
    unit: str | None = None,
    *,
    signed: bool = False,
) -> str:
    """A value as a person reads it: `121,450 EUR`, `30.6 %`, `+10,190 EUR`, `−45 kEUR`, `Yes`, `—`."""
    if value is None:
        return NONE
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, str):
        return value
    if not value.is_finite() or (value != 0 and value.adjusted() >= DIGITS):
        # A value no report needs, which no page writes: `1e400` is read as infinite, and a computed
        # column of products can reach thousands of digits.
        raise ReportRefusedError(
            [f"A value has more than {DIGITS} digits before its decimal point, or is not a number."]
        )
    scaled = value * 100 if form == "percent" else value
    places = _places(value, form, decimals)
    with localcontext(prec=DIGITS + 12):
        rounded = scaled.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    text = f"{abs(rounded):,.{places}f}"
    if rounded < 0:
        text = MINUS + text
    elif signed and rounded > 0:
        text = "+" + text
    if form == "percent":
        return f"{text} %"
    return f"{text} {unit}" if unit else text


def exact(value: _Value) -> str | None:
    """A number as its exact decimal, for the renderer's geometry and order; `None` for anything else."""
    if isinstance(value, Decimal) and value.is_finite():
        # A tiny value as its exponent: `1E-300`, not three hundred zeros.
        return format(value, "f") if value == 0 or value.adjusted() > -DIGITS else str(value)
    return None


def _cell(text: str, value: _Value = None) -> dict[str, str]:
    said = exact(value)
    return {"text": text} if said is None else {"text": text, "value": said}


def _is_change(tree: Node) -> bool:
    """A difference, or a difference over something: what reads as a change, and carries its sign."""
    if isinstance(tree, Arithmetic) and tree.op == "-":
        return True
    return isinstance(tree, Arithmetic) and tree.op == "/" and _is_change(tree.left)


def _expression_is_change(expression: str) -> bool:
    try:
        return _is_change(parse(expression))
    except ExpressionError:  # checked already; a change is only a way to write it
        return False


class _Forms:
    """How the figures of one report are written: their format, and whether they are a change."""

    def __init__(self, report: Report) -> None:
        self.datasets = {dataset.name: dataset for dataset in report.datasets}

    def computed(self, dataset: str, column: str) -> str | None:
        """The expression of a computed column, looked for in the dataset and the ones it unites."""
        found = self.datasets.get(dataset)
        if found is None:
            return None
        for computed in found.computed:
            if computed.name == column:
                return computed.expression
        for source in found.union or ():
            if (expression := self.computed(source, column)) is not None:
                return expression
        return None

    def described(self, dataset: str, name: str) -> dict[str, str | None]:
        """The label and the unit of a column, declared or computed."""
        found = self.datasets.get(dataset)
        for column in [*(found.columns if found else ()), *(found.computed if found else ())]:
            if column.name == name:
                return {"label": column.label or name, "unit": column.unit}
        return {"label": name, "unit": None}

    def form(self, dataset: str, figure: ReportFigure, fallback: str = "number") -> str:
        """Its own format, else its measure's, else a count's or a number's (as `resolve_report` says)."""
        if figure.format is not None:
            return figure.format
        value = figure.value
        if isinstance(value, MeasureValue):
            found = self.datasets[dataset]
            measure = next(m for m in found.measures if m.name == value.measure)
            return measure.format or "number"
        if isinstance(value, AggregateValue) and value.aggregate == "count":
            return "integer"
        return fallback

    def signed(self, dataset: str, figure: ReportFigure) -> bool:
        value = figure.value
        if isinstance(value, MeasureValue):
            found = self.datasets[dataset]
            measure = next(m for m in found.measures if m.name == value.measure)
            return _expression_is_change(measure.expression)
        if isinstance(value, AggregateValue) and value.column is not None and value.aggregate != "count":
            expression = self.computed(dataset, value.column)
            return expression is not None and _expression_is_change(expression)
        return False


# ── Blocks as the renderer reads them ──────────────────────────────────────────────────────────────────


def _column(column: ResolvedColumn) -> dict[str, Any]:
    return {"label": column.label, "unit": column.unit, "numeric": column.type in ("number", "integer")}


def _figures(block: ResolvedFigures, forms: _Forms) -> dict[str, Any]:
    items = []
    for figure, item in zip(block.block.items, block.items, strict=True):
        signed = forms.signed(block.block.dataset, figure)
        text = shown(item.value, item.format, item.decimals, item.unit, signed=signed)
        items.append({"label": item.label, **_cell(text, item.value)})
    return {"type": "figures", "items": items}


def _chart(chart: ResolvedChart, forms: _Forms) -> dict[str, Any]:
    block = chart.block
    common = {"type": "chart", "kind": block.kind, "title": block.title, "show_table": block.show_table}
    x = {"label": chart.x.label, "unit": chart.x.unit}
    if block.kind == "scatter":
        assert block.y is not None
        return {
            **common,
            "x": x,
            "y": forms.described(block.dataset, block.y),
            "categories": [],
            "series": [],
            "points": [
                {"x": _cell(shown(across), across), "y": _cell(shown(up), up)} for across, up in chart.points
            ],
        }
    series = []
    for figure, resolved in zip(block.series or [], chart.series, strict=True):
        signed = forms.signed(block.dataset, figure)
        values = [
            _cell(shown(v, resolved.format, resolved.decimals, resolved.unit, signed=signed), v)
            for v in resolved.values
        ]
        series.append(
            {"label": resolved.label, "unit": resolved.unit, "format": resolved.format, "values": values}
        )
    categories = ["(none)" if key is None else shown(key) for key in chart.categories]
    return {**common, "x": x, "categories": categories, "series": series, "points": []}


def _table(table: ResolvedTable, forms: _Forms) -> dict[str, Any]:
    block = table.block
    columns = [_column(c) for c in table.columns]
    # (format, decimals, signed) of each column: a grouped table's values are written as their figure says.
    written: list[tuple[str, int | None, bool]] = []
    for column in table.columns:
        written.append(("integer" if column.type == "integer" else "number", None, False))
    if block.values is not None:
        for index, figure in enumerate(block.values, start=1):
            form = forms.form(block.dataset, figure)
            written[index] = (form, figure.decimals, forms.signed(block.dataset, figure))
    else:
        for index, name in enumerate(block.columns or []):
            if (expression := forms.computed(block.dataset, name)) is not None:
                form, decimals, _ = written[index]
                written[index] = (form, decimals, _expression_is_change(expression))

    def row_of(values: Sequence[_Value]) -> list[dict[str, str]]:
        return [
            _cell(shown(value, form, decimals, signed=signed), value)
            for value, (form, decimals, signed) in zip(values, written, strict=True)
        ]

    totals = None
    if table.totals is not None:
        totals = [{"text": TOTAL}, *row_of(table.totals)[1:]]
    return {
        "type": "table",
        "title": block.title,
        "columns": columns,
        "rows": [row_of(row) for row in table.rows],
        "totals": totals,
        "page_size": block.page_size,
    }


def _timeline(timeline: ResolvedTimeline) -> dict[str, Any]:
    return {
        "type": "timeline",
        "entries": [
            {
                "date": shown(entry.date),
                "title": shown(entry.title),
                "text": None if entry.text is None else shown(entry.text),
            }
            for entry in timeline.entries
        ],
    }


def _text(text: ResolvedText) -> dict[str, Any]:
    block = text.block
    if block.type == "heading":
        return {"type": "heading", "level": block.level, "text": block.text}
    if block.type == "text":
        return {"type": "text", "markdown": block.markdown}
    if block.type == "callout":
        return {"type": "callout", "tone": block.tone, "title": block.title, "markdown": block.markdown}
    return {"type": "divider"}


def _block(block: ResolvedBlock, forms: _Forms) -> dict[str, Any]:
    if isinstance(block, ResolvedFigures):
        return _figures(block, forms)
    if isinstance(block, ResolvedChart):
        return _chart(block, forms)
    if isinstance(block, ResolvedTable):
        return _table(block, forms)
    if isinstance(block, ResolvedTimeline):
        return _timeline(block)
    if isinstance(block, ResolvedColumns):
        return {
            "type": "columns",
            "columns": [[_block(inner, forms) for inner in column] for column in block.columns],
        }
    return _text(block)


def page_data(resolved: ResolvedReport) -> dict[str, Any]:
    """What the renderer draws: the report's blocks, every figure computed and written."""
    forms = _Forms(resolved.report)
    return {
        "format": FORMAT,
        "title": resolved.report.title,
        "layout": resolved.report.layout,
        "blocks": [_block(block, forms) for block in resolved.blocks],
    }


def inert(value: Any) -> str:
    """`value` as JSON no HTML parser ends early: `<`, `>` and `&` never appear in it."""
    said = json.dumps(value, ensure_ascii=True, separators=(",", ":"))
    return said.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="x-dns-prefetch-control" content="off">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>@TITLE@</title></head><body>
<main id="report" aria-busy="true"></main>
<script type="application/json" id="report-data">@DATA@</script>
<script src="/libs/@RENDERER@"></script>
</body></html>
"""


def report_document(resolved: ResolvedReport, renderer: str) -> bytes:
    """The page of a resolved report: its data, inert, and the platform's renderer."""
    page = _PAGE.replace("@RENDERER@", renderer)
    # The title and the data go last: what they hold is never searched for the other marks.
    page = page.replace("@TITLE@", escape(resolved.report.title, quote=True))
    return page.replace("@DATA@", inert(page_data(resolved))).encode()
