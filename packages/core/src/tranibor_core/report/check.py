# SPDX-License-Identifier: Apache-2.0
"""The check of a report beyond its schema (ADR 0309 §2 and §6, S97-05).

`report.schema.json` and `tranibor_contracts.report.Report` check the structure. What they cannot check needs
the whole document: that every dataset, column, measure and parameter a block or an expression names exists,
that an expression is of the grammar, that its types and units agree, that a measure types no number, and that
inline rows hold what their columns declare. `check_report` does both and refuses a report with sentences that
say what to correct, written for the model that wrote it.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from pydantic import ValidationError
from tranibor_contracts.report import (
    AggregateValue,
    ChartBlock,
    ColumnsBlock,
    FiguresBlock,
    HeadingBlock,
    MeasureValue,
    ParameterValue,
    Report,
    ReportBlock,
    ReportColumn,
    ReportDataset,
    ReportFigure,
    TableBlock,
    TimelineBlock,
)

from .expression import (
    KEYWORDS,
    Among,
    Arithmetic,
    Call,
    Compare,
    ExpressionError,
    Logic,
    Name,
    Negate,
    Node,
    Not,
    Number,
    Text,
    parse,
)

#: The most sentences a refusal holds; the rest is counted.
MAX_PROBLEMS = 20
#: The most characters of a value a refusal quotes back.
ECHOED = 80
#: The most digits a number of a report has before its decimal point: a cell, a parameter, a value written.
DIGITS = 24
_LARGEST_INT = 10**DIGITS
#: The aggregates a measure may call.
AGGREGATES = frozenset({"sum", "mean", "count", "min", "max", "first", "last"})
#: The functions any expression may call.
FUNCTIONS = frozenset({"if", "abs", "round"})
_DATE = re.compile(r"^\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?$")

#: What an expression yields: a number, a text or a boolean; `?` once a problem was found in it.
Kind = Literal["number", "text", "boolean", "?"]


class ReportRefusedError(ValueError):
    """A report that cannot be drawn; `problems` are the sentences that say why."""

    def __init__(self, problems: Sequence[str]) -> None:
        shown = list(problems[:MAX_PROBLEMS])
        if len(problems) > MAX_PROBLEMS:
            shown.append(f"And {len(problems) - MAX_PROBLEMS} more.")
        self.problems: tuple[str, ...] = tuple(shown)
        super().__init__("The report is refused. " + " ".join(self.problems))


@dataclass(frozen=True, slots=True)
class Field:
    """A column a block or an expression may name: declared, or computed."""

    name: str
    type: str
    unit: str | None
    label: str


@dataclass
class Shape:
    """What a dataset offers once checked: its fields in order and its measures."""

    name: str
    fields: dict[str, Field]
    measures: dict[str, Any] = field(default_factory=dict)


def echoed(value: Any) -> str:
    """A value quoted in a sentence, cut at `ECHOED` characters: a refusal never echoes a whole cell."""
    said = repr(value)
    return said if len(said) <= ECHOED else f"{said[: ECHOED - 1]}…"


def too_large(value: float | int | Decimal) -> bool:
    """Not finite, or more than `DIGITS` digits before the decimal point: a value no report needs, which
    no page writes and whose arithmetic fails (S97-06's security review: `1e400` is read as infinite)."""
    if isinstance(value, Decimal):
        return not value.is_finite() or abs(value) >= Decimal(10) ** DIGITS
    if isinstance(value, float):
        return not math.isfinite(value) or abs(value) >= float(10**DIGITS)
    return bool(abs(value) >= _LARGEST_INT)


def kind_of(column_type: str) -> Kind:
    if column_type in ("number", "integer"):
        return "number"
    if column_type == "boolean":
        return "boolean"
    return "text"  # text and date: a date is ISO text, and compares as text


def _names(items: Sequence[str]) -> str:
    return ", ".join(f"`{n}`" for n in items) if items else "none"


def check_report(document: Report | Mapping[str, Any]) -> Report:
    """The report, checked; `ReportRefusedError` with sentences that say which name is wrong and where."""
    if isinstance(document, Report):
        report = document
    else:
        try:
            report = Report.model_validate(document)
        except ValidationError as error:
            raise ReportRefusedError([_sentence(e) for e in error.errors()]) from None
    problems: list[str] = []
    shapes = _check_datasets(report, problems)
    for where, block in _walk(report.blocks):
        _check_block(where, block, report, shapes, problems)
    if report.layout == "slides":
        first = report.blocks[0]
        if not (isinstance(first, HeadingBlock) and first.level == 1):
            problems.append("A report in slides starts with a heading of level 1: each one starts a slide.")
    if problems:
        raise ReportRefusedError(problems)
    return report


def _sentence(error: Mapping[str, Any]) -> str:
    where = ".".join(str(part) for part in error.get("loc", ()))
    return f"At `{where}`: {error.get('msg', 'not valid')}." if where else f"{error.get('msg', 'Not valid')}."


def _walk(blocks: Sequence[Any], prefix: str = "") -> Iterator[tuple[str, Any]]:
    for index, block in enumerate(blocks, start=1):
        where = f"{prefix}block {index} ({block.type})"
        yield where, block
        if isinstance(block, ColumnsBlock):
            for column_index, inner in enumerate(block.columns, start=1):
                yield from _walk(inner, f"{where}, column {column_index}, ")


# ── Datasets ──────────────────────────────────────────────────────────────────────────────────────────────


def _check_datasets(report: Report, problems: list[str]) -> dict[str, Shape]:
    parameters = {p.name: p for p in report.parameters}
    seen: set[str] = set()
    for parameter in report.parameters:
        if parameter.name in seen:
            problems.append(f"The report defines the parameter `{parameter.name}` twice.")
        seen.add(parameter.name)
        if parameter.name in KEYWORDS:
            problems.append(f"`{parameter.name}` is a word of the expressions and cannot name a parameter.")
        if too_large(parameter.value):
            problems.append(
                f"The parameter `{parameter.name}` is not a number of at most {DIGITS} digits before its "
                "decimal point."
            )
    by_name: dict[str, ReportDataset] = {}
    for dataset in report.datasets:
        if dataset.name in by_name:
            problems.append(f"The report defines the dataset `{dataset.name}` twice.")
        by_name.setdefault(dataset.name, dataset)
    shapes: dict[str, Shape] = {}
    for dataset in report.datasets:
        if dataset.name in shapes:
            continue
        shapes[dataset.name] = _check_dataset(dataset, by_name, parameters, problems)
    return shapes


def _declared(dataset: ReportDataset) -> dict[str, Field]:
    """The fields of a dataset as declared, without checking: what a union reads from its sources."""
    fields = {c.name: Field(c.name, c.type, c.unit, c.label or c.name) for c in dataset.columns}
    for computed in dataset.computed:
        fields.setdefault(
            computed.name, Field(computed.name, computed.type, computed.unit, computed.label or computed.name)
        )
    return fields


def _check_dataset(
    dataset: ReportDataset,
    datasets: Mapping[str, ReportDataset],
    parameters: Mapping[str, Any],
    problems: list[str],
) -> Shape:
    name = dataset.name
    fields: dict[str, Field] = {}
    for column in dataset.columns:
        _check_field_name(name, column.name, fields, parameters, problems)
        fields[column.name] = Field(column.name, column.type, column.unit, column.label or column.name)
    if dataset.rows is not None:
        _check_rows(name, dataset.columns, dataset.rows, problems)
    if dataset.union is not None:
        _check_union(dataset, datasets, problems)
    for computed in dataset.computed:
        _check_field_name(name, computed.name, fields, parameters, problems)
        where = f"The computed column `{computed.name}` of the dataset `{name}`"
        later = [c.name for c in dataset.computed]
        scope = _Scope(name, fields, parameters, "row", where, later=later[later.index(computed.name) + 1 :])
        scope.itself = computed.name
        typed = scope.check(computed.expression, problems)
        if typed is not None:
            kind, unit = typed
            if kind != "?" and kind != kind_of(computed.type):
                problems.append(f"{where} is declared {computed.type} but its expression yields a {kind}.")
            if computed.unit and unit not in (None, "?") and unit != computed.unit:
                problems.append(f"{where} is declared in {computed.unit} but its expression is in {unit}.")
            if not scope.columns_named:
                problems.append(
                    f"{where} names no column: a value that is the same for every row is a parameter of the "
                    "report, stated with its label."
                )
        fields[computed.name] = Field(
            computed.name, computed.type, computed.unit, computed.label or computed.name
        )
    measures: dict[str, Any] = {}
    for measure in dataset.measures:
        if measure.name in measures:
            problems.append(f"The dataset `{name}` defines the measure `{measure.name}` twice.")
        measures[measure.name] = measure
        where = f"The measure `{measure.name}` of the dataset `{name}`"
        typed = _Scope(name, fields, parameters, "measure", where).check(measure.expression, problems)
        if typed is not None and typed[0] not in ("number", "?"):
            problems.append(f"{where} yields a {typed[0]}: a measure is a number.")
    return Shape(name, fields, measures)


def _check_field_name(
    dataset: str, name: str, fields: Mapping[str, Field], parameters: Mapping[str, Any], problems: list[str]
) -> None:
    if name in fields:
        problems.append(f"The dataset `{dataset}` has two columns named `{name}`.")
    if name in KEYWORDS:
        problems.append(f"`{name}` is a word of the expressions and cannot name a column of `{dataset}`.")
    if name in parameters:
        problems.append(
            f"`{name}` names both a column of the dataset `{dataset}` and a parameter of the report."
        )


def cell_problem(cell: Any, column: ReportColumn) -> str | None:
    """Why a cell does not hold what its column declares, or None when it does (null always does)."""
    if cell is None:
        return None
    if column.type in ("number", "integer") and (
        isinstance(cell, bool) or not isinstance(cell, int | float | Decimal)
    ):
        return "holds numbers" if column.type == "number" else "holds whole numbers"
    if column.type in ("number", "integer") and too_large(cell):
        return f"holds numbers of at most {DIGITS} digits before the decimal point"
    if column.type == "integer" and cell != int(cell):
        return "holds whole numbers"
    if column.type == "text" and not isinstance(cell, str):
        return "holds texts"
    if column.type == "date" and not (isinstance(cell, str) and _DATE.match(cell)):
        return "holds dates written YYYY, YYYY-MM or YYYY-MM-DD"
    if column.type == "boolean" and not isinstance(cell, bool):
        return "holds true or false"
    return None


def _check_rows(
    dataset: str, columns: Sequence[ReportColumn], rows: Sequence[Sequence[Any]], problems: list[str]
) -> None:
    found = 0
    for number, row in enumerate(rows, start=1):
        if found >= 5:
            problems.append(f"The dataset `{dataset}` has more rows that do not match its columns.")
            return
        if len(row) != len(columns):
            problems.append(
                f"Row {number} of the dataset `{dataset}` has {len(row)} cells for {len(columns)} columns."
            )
            found += 1
            continue
        for cell, column in zip(row, columns, strict=True):
            why = cell_problem(cell, column)
            if why is not None:
                problems.append(
                    f"Row {number} of the dataset `{dataset}`: the column `{column.name}` {why}, not "
                    f"{echoed(cell)}."
                )
                found += 1


def _check_union(dataset: ReportDataset, datasets: Mapping[str, ReportDataset], problems: list[str]) -> None:
    name = dataset.name
    for source_name in dataset.union or []:
        source = datasets.get(source_name)
        if source is None:
            problems.append(
                f"The dataset `{name}` unites `{source_name}`, which the report does not define; its "
                f"datasets are {_names(list(datasets))}."
            )
            continue
        if source_name == name or source.union is not None:
            problems.append(
                f"The dataset `{name}` unites `{source_name}`, which is itself a union: unite datasets of "
                "rows."
            )
            continue
        offered = _declared(source)
        for column in dataset.columns:
            found = offered.get(column.name)
            if found is None:
                problems.append(
                    f"The dataset `{name}` takes the column `{column.name}` from `{source_name}`, which has "
                    f"no such column; its columns are {_names(list(offered))}."
                )
                continue
            if kind_of(found.type) != kind_of(column.type) or (
                column.type == "integer" and found.type == "number"
            ):
                problems.append(
                    f"The column `{column.name}` of `{name}` is {column.type}, but `{source_name}` holds it "
                    f"as {found.type}."
                )
            if (found.unit or None) != (column.unit or None):
                problems.append(
                    f"The column `{column.name}` of `{name}` is in {column.unit or 'no unit'}, but "
                    f"`{source_name}` holds it in {found.unit or 'no unit'}: a column holds one unit, "
                    f"convert it in `{source_name}` first."
                )


# ── Expressions ───────────────────────────────────────────────────────────────────────────────────────────


class _Scope:
    """Types an expression of a computed column (`row`) or of a measure (`measure`), collecting problems."""

    def __init__(
        self,
        dataset: str,
        fields: Mapping[str, Field],
        parameters: Mapping[str, Any],
        context: Literal["row", "measure"],
        where: str,
        later: Sequence[str] = (),
    ) -> None:
        self.dataset = dataset
        self.fields = fields
        self.parameters = parameters
        self.context = context
        self.where = where
        self.later = set(later)
        self.itself: str | None = None
        self.columns_named: set[str] = set()
        self.problems: list[str] = []

    def check(self, text: str, problems: list[str]) -> tuple[Kind, str | None] | None:
        try:
            tree = parse(text)
        except ExpressionError as error:
            problems.append(f"{self.where} is not an expression of the grammar: {error}.")
            return None
        typed = self.type_of(tree)
        problems.extend(self.problems)
        return typed

    def fail(self, sentence: str) -> tuple[Kind, str | None]:
        self.problems.append(f"{self.where} {sentence}")
        return "?", "?"

    def type_of(self, node: Node) -> tuple[Kind, str | None]:
        if isinstance(node, Number):
            return self.literal(node)
        if isinstance(node, Text):
            return "text", None
        if isinstance(node, Name):
            return self.name(node.name)
        if isinstance(node, Negate):
            return self.number(node.operand, "`-`")
        if isinstance(node, Arithmetic):
            return self.arithmetic(node)
        if isinstance(node, Compare | Among):
            return self.comparison(node)
        if isinstance(node, Logic):
            self.boolean(node.left, f"`{node.op}`")
            self.boolean(node.right, f"`{node.op}`")
            return "boolean", None
        if isinstance(node, Not):
            self.boolean(node.operand, "`not`")
            return "boolean", None
        return self.call(node)

    def literal(self, node: Number) -> tuple[Kind, str | None]:
        if self.context == "measure":
            return self.fail(
                f"types the number {node.value}: a figure is computed from the dataset, and a constant it "
                "needs is a parameter of the report, stated with its label."
            )
        return "number", None

    def comparison(self, node: Compare | Among) -> tuple[Kind, str | None]:
        if isinstance(node, Among):
            left = self.type_of(node.left)[0]
            for option in node.options:
                option_kind = "number" if isinstance(option, Number) else "text"
                if left not in ("?", option_kind):
                    return self.fail(f"looks for a {left} among {option_kind}s.")
            return "boolean", None
        left, right = self.type_of(node.left)[0], self.type_of(node.right)[0]
        if "?" in (left, right):
            return "boolean", None
        if left != right:
            return self.fail(f"compares a {left} with a {right}.")
        if node.op not in ("==", "!=") and left == "boolean":
            return self.fail(f"orders booleans with `{node.op}`.")
        return "boolean", None

    def name(self, name: str) -> tuple[Kind, str | None]:
        if name in self.parameters:
            return "number", self.parameters[name].unit
        if name in self.fields:
            if self.context == "measure":
                return self.fail(
                    f"names the column `{name}` outside an aggregate: a measure aggregates it, as "
                    f"sum({name})."
                )
            self.columns_named.add(name)
            found = self.fields[name]
            return kind_of(found.type), found.unit
        if name == self.itself:
            return self.fail("names itself: a computed column is computed from the columns before it.")
        if name in self.later:
            return self.fail(
                f"names `{name}`, which is computed after it: computed columns are read in order."
            )
        return self.fail(
            f"names `{name}`, which is neither a column of the dataset `{self.dataset}` nor a parameter of "
            f"the report; its columns are {_names(list(self.fields))}, the parameters "
            f"{_names(list(self.parameters))}."
        )

    def number(self, node: Node, what: str) -> tuple[Kind, str | None]:
        kind, unit = self.type_of(node)
        if kind not in ("number", "?"):
            return self.fail(f"applies {what} to a {kind}.")
        return "number", unit

    def boolean(self, node: Node, what: str) -> None:
        kind = self.type_of(node)[0]
        if kind not in ("boolean", "?"):
            self.fail(f"applies {what} to a {kind}.")

    def arithmetic(self, node: Arithmetic) -> tuple[Kind, str | None]:
        _, left = self.number(node.left, f"`{node.op}`")
        _, right = self.number(node.right, f"`{node.op}`")
        if node.op in ("+", "-"):
            if left not in (None, "?") and right not in (None, "?") and left != right:
                verb = "adds" if node.op == "+" else "subtracts"
                return self.fail(f"{verb} {left} and {right}: convert one of them first.")
            return "number", left if left not in (None, "?") else right
        if left is None:
            return "number", right
        if right is None:
            return "number", left
        return "number", "?"

    def call(self, node: Call) -> tuple[Kind, str | None]:
        function, args = node.function, node.args
        if function in AGGREGATES:
            if self.context == "row":
                return self.fail(
                    f"calls `{function}`: an aggregate belongs to a measure, not to a computed column."
                )
            return self.aggregate(function, args)
        if function not in FUNCTIONS:
            offered = sorted(FUNCTIONS | (AGGREGATES if self.context == "measure" else set()))
            return self.fail(
                f"calls `{function}`, which the grammar does not have; it has {_names(offered)}."
            )
        if function == "if":
            if len(args) != 3:
                return self.fail("calls `if` with a condition, a value and another value, not more nor less.")
            self.boolean(args[0], "`if`")
            then, other = self.type_of(args[1]), self.type_of(args[2])
            if "?" in (then[0], other[0]):
                return "?", "?"
            if then[0] != other[0]:
                return self.fail(f"has an `if` that yields a {then[0]} or a {other[0]}.")
            return then[0], then[1] if then[1] == other[1] else "?"
        if function == "abs":
            if len(args) != 1:
                return self.fail("calls `abs` with one value.")
            return self.number(args[0], "`abs`")
        if len(args) != 2 or not (isinstance(args[1], Number) and args[1].value == int(args[1].value) <= 6):
            return self.fail("calls `round` with a value and a number of digits from 0 to 6.")
        return self.number(args[0], "`round`")

    def aggregate(self, function: str, args: Sequence[Node]) -> tuple[Kind, str | None]:
        if function == "count":
            if args:
                return self.fail("calls `count` with an argument: count() counts the rows.")
            return "number", None
        if len(args) != 1 or not isinstance(args[0], Name):
            return self.fail(
                f"calls `{function}` with something other than one column: compute a column first."
            )
        column = args[0].name
        found = self.fields.get(column)
        if found is None:
            return self.fail(
                f"aggregates `{column}`, which the dataset `{self.dataset}` has no column of; its columns "
                f"are {_names(list(self.fields))}."
            )
        if kind_of(found.type) != "number":
            return self.fail(f"aggregates `{column}`, which holds {found.type}s, not numbers.")
        self.columns_named.add(column)
        return "number", found.unit


# ── Blocks ────────────────────────────────────────────────────────────────────────────────────────────────


def _check_block(
    where: str, block: ReportBlock, report: Report, shapes: Mapping[str, Shape], problems: list[str]
) -> None:
    dataset_name = getattr(block, "dataset", None)
    if dataset_name is None:
        return
    shape = shapes.get(dataset_name)
    if shape is None:
        problems.append(
            f"{_cap(where)} names the dataset `{dataset_name}`, which the report does not define; its "
            f"datasets are {_names(list(shapes))}."
        )
        return
    names, figures = _named_by(where, block, shape, problems)
    for column in names:
        if column not in shape.fields:
            problems.append(_no_column(where, column, shape))
    for figure in figures:
        _check_value(where, figure, report, shape, problems)


def _named_by(
    where: str, block: ReportBlock, shape: Shape, problems: list[str]
) -> tuple[list[str], list[ReportFigure]]:
    """The columns and the figures a block names, and what its kind refuses beyond them."""
    if isinstance(block, FiguresBlock):
        return [], list(block.items)
    if isinstance(block, ChartBlock):
        names = [block.x] + ([block.y] if block.y else [])
        figures = list(block.series or [])
        if block.kind == "scatter":
            for axis in names:
                found = shape.fields.get(axis)
                if found is not None and kind_of(found.type) != "number":
                    problems.append(
                        f"{_cap(where)} draws `{axis}` on an axis of a scatter, but it holds {found.type}s."
                    )
        if block.kind == "doughnut" and len(figures) != 1:
            problems.append(f"{_cap(where)} is a doughnut with {len(figures)} series: a doughnut has one.")
        return names, figures
    if isinstance(block, TableBlock):
        names = list(block.columns or []) + ([block.group_by] if block.group_by else [])
        if block.sort is not None:
            names.append(block.sort.column)
        return names, list(block.values or [])
    assert isinstance(block, TimelineBlock)
    found = shape.fields.get(block.date)
    if found is not None and found.type != "date":
        problems.append(
            f"{_cap(where)} orders its entries by `{block.date}`, which holds {found.type}s, not dates."
        )
    return [block.date, block.title] + ([block.text] if block.text else []), []


def _check_value(where: str, figure: ReportFigure, report: Report, shape: Shape, problems: list[str]) -> None:
    value = figure.value
    if isinstance(value, AggregateValue) and value.column is not None:
        found = shape.fields.get(value.column)
        if found is None:
            problems.append(_no_column(where, value.column, shape))
        elif kind_of(found.type) != "number":
            problems.append(
                f"{_cap(where)} shows the {value.aggregate} of `{value.column}`, which holds {found.type}s, "
                "not numbers."
            )
    elif isinstance(value, MeasureValue) and value.measure not in shape.measures:
        problems.append(
            f"{_cap(where)} names the measure `{value.measure}`, which the dataset `{shape.name}` does not "
            f"define; its measures are {_names(list(shape.measures))}."
        )
    elif isinstance(value, ParameterValue) and value.parameter not in {p.name for p in report.parameters}:
        problems.append(
            f"{_cap(where)} names the parameter `{value.parameter}`, which the report does not state; its "
            f"parameters are {_names([p.name for p in report.parameters])}."
        )


def _no_column(where: str, column: str, shape: Shape) -> str:
    return (
        f"{_cap(where)} names the column `{column}` of the dataset `{shape.name}`, which has no such "
        f"column; its columns are {_names(list(shape.fields))}."
    )


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]
