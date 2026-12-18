# SPDX-License-Identifier: Apache-2.0
"""Every figure of a report, computed from its datasets (ADR 0309 §2, S97-05).

`resolve_report` is the one function that turns a report into what is drawn: the rows of each dataset with
their computed columns, then each block's figures, groups, series, rows and entries. The report's page
(S97-06) and its exports (S97-07) both draw a `ResolvedReport`, so a figure is the same in the page, the
deck, the document and the sheet. It checks the report first (`check_report`), never draws an unchecked
one, and does no I/O: the rows of a dataset kept in a file of the run are handed in by `load_rows`.

Numbers are `Decimal`, read from the text of the JSON number, so `24250 * 1.17` is `28372.50` and not a
float's `28372.499999999996`. A division by zero, an aggregate of no value and any arithmetic on a null
give a null, which a renderer writes as a dash.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Any

from tranibor_contracts.report import (
    AggregateValue,
    CalloutBlock,
    ChartBlock,
    ColumnsBlock,
    DividerBlock,
    FiguresBlock,
    HeadingBlock,
    MeasureValue,
    Report,
    ReportColumn,
    ReportDataset,
    ReportFigure,
    TableBlock,
    TextBlock,
    TimelineBlock,
)

from .bound import budgeted, refuse_if_heavy, spend
from .check import DIGITS, ReportRefusedError, cell_problem, check_report, echoed
from .expression import Among, Arithmetic, Call, Compare, Logic, Name, Negate, Node, Not, Number, Text, parse

#: A value of a cell or of an expression once read.
Value = Decimal | str | bool | None
Row = dict[str, Value]
#: Reads the cells of a dataset kept in a file of the run: (dataset name, path) -> rows in column order.
LoadRows = Callable[[str, str], Sequence[Sequence[Any]]]


@dataclass(frozen=True, slots=True)
class ResolvedFigure:
    label: str
    value: Decimal | None
    unit: str | None
    format: str
    decimals: int | None


@dataclass(frozen=True, slots=True)
class ResolvedColumn:
    name: str
    label: str
    type: str
    unit: str | None


@dataclass(frozen=True, slots=True)
class ResolvedFigures:
    """A row of figures, each over all the rows of its dataset."""

    block: FiguresBlock
    items: tuple[ResolvedFigure, ...]


@dataclass(frozen=True, slots=True)
class ResolvedSeries:
    label: str
    unit: str | None
    format: str
    decimals: int | None
    values: tuple[Decimal | None, ...]


@dataclass(frozen=True, slots=True)
class ResolvedChart:
    """Groups of `x` with one value per series, or, for a scatter, one point per row."""

    block: ChartBlock
    x: ResolvedColumn
    categories: tuple[Value, ...]
    series: tuple[ResolvedSeries, ...]
    points: tuple[tuple[Decimal, Decimal], ...]


@dataclass(frozen=True, slots=True)
class ResolvedTable:
    """The rows in the named columns, or one row per group with its values and the total row (computed over
    all the rows, never added up from the groups; its first cell is null, for the renderer's own word)."""

    block: TableBlock
    columns: tuple[ResolvedColumn, ...]
    rows: tuple[tuple[Value, ...], ...]
    totals: tuple[Value, ...] | None


@dataclass(frozen=True, slots=True)
class ResolvedEntry:
    date: Value
    title: Value
    text: Value


@dataclass(frozen=True, slots=True)
class ResolvedTimeline:
    block: TimelineBlock
    entries: tuple[ResolvedEntry, ...]


@dataclass(frozen=True, slots=True)
class ResolvedColumns:
    block: ColumnsBlock
    columns: tuple[tuple[ResolvedBlock, ...], ...]


@dataclass(frozen=True, slots=True)
class ResolvedText:
    """A heading, a text, a callout or a divider: drawn as written, no figure in it."""

    block: HeadingBlock | TextBlock | CalloutBlock | DividerBlock


ResolvedBlock = (
    ResolvedFigures | ResolvedChart | ResolvedTable | ResolvedTimeline | ResolvedColumns | ResolvedText
)


@dataclass(frozen=True, slots=True)
class ResolvedDataset:
    name: str
    columns: tuple[ResolvedColumn, ...]
    rows: tuple[Row, ...]


@dataclass(frozen=True, slots=True)
class ResolvedReport:
    report: Report
    datasets: Mapping[str, ResolvedDataset]
    blocks: tuple[ResolvedBlock, ...]


def resolve_report(
    document: Report | Mapping[str, Any], *, load_rows: LoadRows | None = None
) -> ResolvedReport:
    """Every figure of a report; `ReportRefusedError` when it does not pass `check_report`, a file's rows do
    not hold what their columns declare, it weighs more than `bound.MAX_VALUES` (refused before anything is
    computed), its computation passes `bound.MAX_OPERATIONS`, or a number cannot be computed."""
    try:
        report = check_report(document)
        raw = _raw_rows(report, load_rows)
        refuse_if_heavy(report, raw)
        with budgeted():
            parameters = {p.name: Decimal(str(p.value)) for p in report.parameters}
            by_name = {d.name: d for d in report.datasets}
            datasets: dict[str, ResolvedDataset] = {}
            for dataset in sorted(report.datasets, key=lambda d: d.union is not None):  # unions last
                datasets[dataset.name] = _resolve_dataset(dataset, raw, datasets, parameters)
            context = _Context(report, by_name, datasets, parameters)
            return ResolvedReport(report, datasets, tuple(context.block(b) for b in report.blocks))
    except ArithmeticError:
        # The cells and parameters are bounded, yet a chain of products can still overflow a decimal.
        raise ReportRefusedError(
            ["A value of the report cannot be computed: a product or a quotient is too large for a number."]
        ) from None
    except RecursionError:
        raise ReportRefusedError(["The report nests deeper than a report is read."]) from None


# ── Rows ──────────────────────────────────────────────────────────────────────────────────────────────────


def _read(cell: Any) -> Value:
    if cell is None or isinstance(cell, bool | str):
        return cell
    return Decimal(str(cell))


def _coerce(cell: Any, column: ReportColumn) -> Any:
    """A file's text cell as the JSON value its column declares; anything else as it is."""
    if not isinstance(cell, str) or column.type in ("text", "date"):
        return None if cell == "" else cell
    text = cell.strip()
    if text == "":
        return None
    if column.type == "boolean":
        return {"true": True, "false": False}.get(text.lower(), cell)
    try:
        return Decimal(text)
    except ArithmeticError:
        return cell


def _raw_rows(report: Report, load_rows: LoadRows | None) -> dict[str, Sequence[Sequence[Any]]]:
    """The cells of each dataset that is not a union: inline, or read from its file and checked."""
    raw: dict[str, Sequence[Sequence[Any]]] = {}
    for dataset in report.datasets:
        if dataset.union is not None:
            continue
        if dataset.file is not None:
            if load_rows is None:
                raise ReportRefusedError(
                    [f"The rows of the dataset `{dataset.name}` are in a file, and none was read."]
                )
            read = [
                [_coerce(c, col) for c, col in zip(r, dataset.columns, strict=False)]
                for r in load_rows(dataset.name, dataset.file.path)
            ]
            _refuse_bad_cells(dataset, read)
            raw[dataset.name] = read
        else:
            raw[dataset.name] = dataset.rows or []
    return raw


def _resolve_dataset(
    dataset: ReportDataset,
    raw: Mapping[str, Sequence[Sequence[Any]]],
    done: Mapping[str, ResolvedDataset],
    parameters: Mapping[str, Decimal],
) -> ResolvedDataset:
    rows: list[Row] = []
    if dataset.union is not None:
        for source in dataset.union:
            rows.extend({c.name: row[c.name] for c in dataset.columns} for row in done[source].rows)
    else:
        rows = [
            {c.name: _read(cell) for c, cell in zip(dataset.columns, row, strict=True)}
            for row in raw[dataset.name]
        ]
    columns = [_column(c.name, c.label, c.type, c.unit) for c in dataset.columns]
    for computed in dataset.computed:
        tree = parse(computed.expression)
        for row in rows:
            value = _row_value(tree, row, parameters)
            if computed.type == "integer" and isinstance(value, Decimal):
                value = value.to_integral_value()
            row[computed.name] = value
        columns.append(_column(computed.name, computed.label, computed.type, computed.unit))
    return ResolvedDataset(dataset.name, tuple(columns), tuple(rows))


def _refuse_bad_cells(dataset: ReportDataset, rows: Sequence[Sequence[Any]]) -> None:
    problems: list[str] = []
    for number, row in enumerate(rows, start=1):
        if len(row) != len(dataset.columns):
            problems.append(
                f"Row {number} of the file of `{dataset.name}` has {len(row)} cells for "
                f"{len(dataset.columns)} columns."
            )
            continue
        for cell, column in zip(row, dataset.columns, strict=True):
            why = cell_problem(cell, column)
            if why is not None:
                problems.append(
                    f"Row {number} of the file of `{dataset.name}`: the column `{column.name}` {why}, not "
                    f"{echoed(cell)}."
                )
    if problems:
        raise ReportRefusedError(problems)


def _column(name: str, label: str | None, type_: str, unit: str | None) -> ResolvedColumn:
    return ResolvedColumn(name, label or name, type_, unit)


# ── Expressions ───────────────────────────────────────────────────────────────────────────────────────────


def _arith(op: str, left: Value, right: Value) -> Value:
    if not isinstance(left, Decimal) or not isinstance(right, Decimal):
        return None
    if op == "+":
        return left + right
    if op == "-":
        return left - right
    if op == "*":
        return left * right
    return None if right == 0 else left / right


def _compare(op: str, left: Value, right: Value) -> bool:
    if left is None or right is None:
        return False
    if op == "==":
        return left == right
    if op == "!=":
        return left != right
    ordered: Any = left
    if op == "<":
        return bool(ordered < right)
    if op == "<=":
        return bool(ordered <= right)
    if op == ">":
        return bool(ordered > right)
    return bool(ordered >= right)


def _evaluate(node: Node, leaf: Callable[[Node], Value]) -> Value:
    """The value of a checked tree; `leaf` reads a name, and an aggregate in a measure. Each node is an
    operation of the resolution's budget."""
    spend(1)
    if isinstance(node, Number):
        return node.value
    if isinstance(node, Text):
        return node.value
    if isinstance(node, Name):
        return leaf(node)
    if isinstance(node, Negate):
        value = _evaluate(node.operand, leaf)
        return -value if isinstance(value, Decimal) else None
    if isinstance(node, Arithmetic):
        return _arith(node.op, _evaluate(node.left, leaf), _evaluate(node.right, leaf))
    if isinstance(node, Compare):
        return _compare(node.op, _evaluate(node.left, leaf), _evaluate(node.right, leaf))
    if isinstance(node, Among):
        value = _evaluate(node.left, leaf)
        return value is not None and any(value == option.value for option in node.options)
    if isinstance(node, Logic):
        left = _evaluate(node.left, leaf) is True
        if node.op == "and":
            return left and _evaluate(node.right, leaf) is True
        return left or _evaluate(node.right, leaf) is True
    if isinstance(node, Not):
        return _evaluate(node.operand, leaf) is not True
    if node.function == "if":
        branch = node.args[1] if _evaluate(node.args[0], leaf) is True else node.args[2]
        return _evaluate(branch, leaf)
    if node.function == "abs":
        value = _evaluate(node.args[0], leaf)
        return abs(value) if isinstance(value, Decimal) else None
    if node.function == "round":
        value = _evaluate(node.args[0], leaf)
        digits = node.args[1]
        assert isinstance(digits, Number)  # checked: a literal from 0 to 6
        if not isinstance(value, Decimal):
            return None
        # Wide enough for the largest value a cell holds with six decimals (28 digits would not be).
        with localcontext(prec=DIGITS * 2 + 12):
            return round(value, int(digits.value))
    return leaf(node)  # an aggregate: only a measure has one, checked


def _row_value(tree: Node, row: Row, parameters: Mapping[str, Decimal]) -> Value:
    def leaf(node: Node) -> Value:
        assert isinstance(node, Name)
        return parameters[node.name] if node.name in parameters else row.get(node.name)

    return _evaluate(tree, leaf)


def aggregate(function: str, column: str | None, rows: Sequence[Row]) -> Decimal | None:
    """An aggregate over rows, nulls skipped: `count` counts rows; `first` and `last` follow their order."""
    spend(max(len(rows), 1))
    if function == "count":
        return Decimal(len(rows))
    assert column is not None
    values = [v for v in (row.get(column) for row in rows) if isinstance(v, Decimal)]
    if function == "sum":
        return sum(values, Decimal(0))
    if not values:
        return None
    if function == "mean":
        return sum(values, Decimal(0)) / len(values)
    if function == "min":
        return min(values)
    if function == "max":
        return max(values)
    if function == "first":
        return values[0]
    return values[-1]


def measure_value(expression: str, rows: Sequence[Row], parameters: Mapping[str, Decimal]) -> Decimal | None:
    """A measure over rows: its aggregates computed on them, then its expression."""

    def leaf(node: Node) -> Value:
        if isinstance(node, Name):
            return parameters.get(node.name)
        assert isinstance(node, Call)
        column = node.args[0] if node.args else None
        return aggregate(node.function, column.name if isinstance(column, Name) else None, rows)

    value = _evaluate(parse(expression), leaf)
    return value if isinstance(value, Decimal) else None


# ── Blocks ────────────────────────────────────────────────────────────────────────────────────────────────


class _Context:
    def __init__(
        self,
        report: Report,
        by_name: Mapping[str, ReportDataset],
        datasets: Mapping[str, ResolvedDataset],
        parameters: Mapping[str, Decimal],
    ) -> None:
        self.report = report
        self.by_name = by_name
        self.datasets = datasets
        self.parameters = parameters
        self.units = {p.name: p.unit for p in report.parameters}

    def block(self, block: Any) -> ResolvedBlock:
        if isinstance(block, FiguresBlock):
            rows = self.datasets[block.dataset].rows
            return ResolvedFigures(block, tuple(self.figure(block.dataset, f, rows) for f in block.items))
        if isinstance(block, ChartBlock):
            return self.chart(block)
        if isinstance(block, TableBlock):
            return self.table(block)
        if isinstance(block, TimelineBlock):
            rows = self.datasets[block.dataset].rows
            entries = [
                ResolvedEntry(
                    r.get(block.date), r.get(block.title), r.get(block.text) if block.text else None
                )
                for r in rows
            ]
            entries.sort(key=lambda e: (e.date is None, str(e.date)))
            return ResolvedTimeline(block, tuple(entries))
        if isinstance(block, ColumnsBlock):
            return ResolvedColumns(
                block, tuple(tuple(self.block(b) for b in column) for column in block.columns)
            )
        return ResolvedText(block)

    def column(self, dataset: str, name: str) -> ResolvedColumn:
        return next(c for c in self.datasets[dataset].columns if c.name == name)

    def value(self, dataset: str, figure: ReportFigure, rows: Sequence[Row]) -> Decimal | None:
        value = figure.value
        if isinstance(value, AggregateValue):
            return aggregate(value.aggregate, value.column, rows)
        if isinstance(value, MeasureValue):
            measure = next(m for m in self.by_name[dataset].measures if m.name == value.measure)
            return measure_value(measure.expression, rows, self.parameters)
        return self.parameters[value.parameter]

    def describe(self, dataset: str, figure: ReportFigure) -> tuple[str | None, str]:
        """The unit and the format of a figure: its own, else its measure's or its column's."""
        value, unit, form = figure.value, figure.unit, figure.format
        if isinstance(value, AggregateValue):
            if value.aggregate == "count":
                return unit, form or "integer"
            assert value.column is not None
            return unit or self.column(dataset, value.column).unit, form or "number"
        if isinstance(value, MeasureValue):
            measure = next(m for m in self.by_name[dataset].measures if m.name == value.measure)
            return unit or measure.unit, form or measure.format or "number"
        return unit or self.units.get(value.parameter), form or "number"

    def figure(self, dataset: str, figure: ReportFigure, rows: Sequence[Row]) -> ResolvedFigure:
        unit, form = self.describe(dataset, figure)
        return ResolvedFigure(figure.label, self.value(dataset, figure, rows), unit, form, figure.decimals)

    def groups(self, rows: Sequence[Row], by: str) -> list[tuple[Value, list[Row]]]:
        found: dict[Any, list[Row]] = {}
        for row in rows:
            found.setdefault(row.get(by), []).append(row)
        return list(found.items())

    def ordered(
        self, groups: list[tuple[Value, list[Row]]], order: str, first: Callable[[list[Row]], Decimal | None]
    ) -> list[tuple[Value, list[Row]]]:
        if order == "label":
            return sorted(groups, key=lambda g: (g[0] is None, g[0] if g[0] is not None else ""))
        if order in ("value_asc", "value_desc"):
            # The first value of each group, computed once.
            firsts = [(first(g[1]), g) for g in groups]
            known = [(v, g) for v, g in firsts if v is not None]
            unknown = [g for v, g in firsts if v is None]
            known.sort(key=lambda pair: pair[0], reverse=order == "value_desc")
            return [g for _, g in known] + unknown
        return groups

    def chart(self, block: ChartBlock) -> ResolvedChart:
        rows = self.datasets[block.dataset].rows
        x = self.column(block.dataset, block.x)
        if block.kind == "scatter":
            assert block.y is not None
            points: list[tuple[Decimal, Decimal]] = []
            for r in rows:
                across, up = r.get(block.x), r.get(block.y)
                if isinstance(across, Decimal) and isinstance(up, Decimal):
                    points.append((across, up))
            return ResolvedChart(block, x, (), (), tuple(points))
        series = list(block.series or [])
        groups = self.ordered(
            self.groups(rows, block.x), block.order, lambda g: self.value(block.dataset, series[0], g)
        )
        resolved = []
        for figure in series:
            unit, form = self.describe(block.dataset, figure)
            values = tuple(self.value(block.dataset, figure, g) for _, g in groups)
            resolved.append(ResolvedSeries(figure.label, unit, form, figure.decimals, values))
        return ResolvedChart(block, x, tuple(k for k, _ in groups), tuple(resolved), ())

    def table(self, block: TableBlock) -> ResolvedTable:
        rows = list(self.datasets[block.dataset].rows)
        if block.columns is not None:
            columns = tuple(self.column(block.dataset, c) for c in block.columns)
            if block.sort is not None:
                by = block.sort.column
                present = [r for r in rows if r.get(by) is not None]
                present.sort(key=lambda r: r[by], reverse=block.sort.direction == "desc")  # type: ignore[arg-type,return-value]
                rows = present + [r for r in rows if r.get(by) is None]
            return ResolvedTable(
                block, columns, tuple(tuple(r.get(c) for c in block.columns) for r in rows), None
            )
        assert block.group_by is not None and block.values is not None
        values = list(block.values)
        groups = self.ordered(
            self.groups(rows, block.group_by), block.order, lambda g: self.value(block.dataset, values[0], g)
        )
        header = [self.column(block.dataset, block.group_by)]
        for figure in values:
            unit, _ = self.describe(block.dataset, figure)
            header.append(ResolvedColumn(figure.label, figure.label, "number", unit))
        body = tuple((key, *(self.value(block.dataset, f, g) for f in values)) for key, g in groups)
        totals = (None, *(self.value(block.dataset, f, rows) for f in values)) if block.totals else None
        return ResolvedTable(block, tuple(header), body, totals)
