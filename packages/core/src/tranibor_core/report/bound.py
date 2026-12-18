# SPDX-License-Identifier: Apache-2.0
"""What a report costs to resolve, bounded before and while it is (ADR 0309 §3, S97-06's security reviews).

The schema bounds each part of a report one by one, not what they multiply to: a union of eight datasets
tabled by two hundred blocks of sixty-four columns is a few kilobytes that would resolve to gigabytes, a
measure of seventy aggregates charted in eight series over five thousand groups is minutes of work, and a
text cell shown by many blocks is written once for each of them. So `resolve_report` (and, through it, the
page of S97-06 and the exports of S97-07) does two things:

- **before**: `weight` counts, from the report and its rows, an upper bound of what resolving it computes and
  writes, and a report over `MAX_VALUES` is refused with a sentence, nothing computed. It counts a cell of
  each dataset; each row an expression of a computed column is evaluated on, once per node of its tree; each
  row an aggregate reads, once per aggregate of a measure and per node of its expression; each cell or point
  a block draws; and the text a block writes from its dataset, one value for every `TEXT_BYTES_A_VALUE`
  bytes.
- **while**: `Budget` counts the operations `_evaluate` and `aggregate` really do, and refuses past
  `MAX_OPERATIONS`, four times the weight's bound: a report whose weight undercounts what it costs still
  stops.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import Any, Final

from tranibor_contracts.report import (
    AggregateValue,
    ChartBlock,
    ColumnsBlock,
    FiguresBlock,
    MeasureValue,
    Report,
    ReportDataset,
    ReportFigure,
    TableBlock,
    TimelineBlock,
)

from .check import ReportRefusedError
from .expression import Among, Arithmetic, Call, Compare, Logic, Negate, Node, Not, Text, parse

#: The most values resolving one report computes and writes, by `weight`. A report of 5,000 rows of ten
#: columns, tabled and charted, weighs about 130,000; the five reports of the corpus a few hundred.
MAX_VALUES: Final = 250_000
#: The bytes of text a block writes from its dataset that count as one value: a page holds at most about
#: 2 MB of text that it does not hold in its own JSON.
TEXT_BYTES_A_VALUE: Final = 8
#: The most operations resolving one report does: nodes of an expression evaluated, rows an aggregate read.
MAX_OPERATIONS: Final = 4 * MAX_VALUES

# ── The weight, before ───────────────────────────────────────────────────────────────────────────────────


@lru_cache(maxsize=4096)
def nodes(expression: str) -> int:
    """How many nodes the tree of a checked expression has."""
    return _count(parse(expression), calls=False)


@lru_cache(maxsize=4096)
def calls(expression: str) -> int:
    """How many calls (aggregates included) a checked expression makes."""
    return _count(parse(expression), calls=True)


def _children(node: Node) -> tuple[Node, ...]:
    if isinstance(node, Negate | Not):
        return (node.operand,)
    if isinstance(node, Arithmetic | Compare | Logic):
        return (node.left, node.right)
    if isinstance(node, Among):
        return (node.left, *node.options)
    if isinstance(node, Call):
        return node.args
    return ()


def _count(tree: Node, *, calls: bool) -> int:
    total, waiting = 0, [tree]
    while waiting:
        node = waiting.pop()
        total += 1 if not calls or isinstance(node, Call) else 0
        waiting.extend(_children(node))
    return total


def _longest_literal(expression: str) -> int:
    longest, waiting = 0, [parse(expression)]
    while waiting:
        node = waiting.pop()
        if isinstance(node, Text):
            longest = max(longest, len(node.value.encode()))
        waiting.extend(_children(node))
    return longest


class _Shape:
    """What `weight` needs of a dataset: its row count, the bytes of text of each column, its longest text."""

    def __init__(self, rows: int, text: dict[str, int], longest: int) -> None:
        self.rows = rows
        self.text = text
        self.longest = longest


def _text_bytes(dataset: ReportDataset, rows: Sequence[Sequence[Any]]) -> tuple[dict[str, int], int]:
    text = dict.fromkeys((c.name for c in dataset.columns), 0)
    longest = 0
    for row in rows:
        for column, cell in zip(dataset.columns, row, strict=False):
            if isinstance(cell, str):
                size = len(cell.encode("utf-8", "surrogatepass"))
                text[column.name] += size
                longest = max(longest, size)
    return text, longest


def _shapes(report: Report, rows: Mapping[str, Sequence[Sequence[Any]]] | None) -> dict[str, _Shape]:
    shapes: dict[str, _Shape] = {}
    for dataset in sorted(report.datasets, key=lambda d: d.union is not None):  # unions after their sources
        if dataset.union is None:
            held = rows.get(dataset.name, ()) if rows is not None else (dataset.rows or ())
            text, longest = _text_bytes(dataset, held)
            shape = _Shape(len(held), text, longest)
        else:
            sources = [shapes[s] for s in dataset.union if s in shapes]
            shape = _Shape(
                sum(s.rows for s in sources),
                {c.name: sum(s.text.get(c.name, 0) for s in sources) for c in dataset.columns},
                max((s.longest for s in sources), default=0),
            )
        for computed in dataset.computed:
            if computed.type == "text":
                # At most the longest text it can take, a cell's or a literal's, on every row.
                each = max(shape.longest, _longest_literal(computed.expression))
                shape.text[computed.name] = shape.rows * each
        shapes[dataset.name] = shape
    return shapes


def _cost(report: Report, dataset: str, figure: ReportFigure) -> int:
    """What one figure costs for each row it is computed over."""
    value = figure.value
    if isinstance(value, AggregateValue):
        return 1
    if isinstance(value, MeasureValue):
        found = next((d for d in report.datasets if d.name == dataset), None)
        measure = next((m for m in found.measures if m.name == value.measure), None) if found else None
        return 1 if measure is None else nodes(measure.expression) + calls(measure.expression)
    return 0


def weight(report: Report, rows: Mapping[str, Sequence[Sequence[Any]]] | None = None) -> int:
    """An upper bound of the values resolving a checked report computes and writes, counted before it does.
    `rows` are the rows of each dataset that is not a union (a file's, read); without them, the inline
    rows."""
    shapes = _shapes(report, rows)
    total = 0
    for dataset in report.datasets:
        many = shapes[dataset.name].rows
        total += many * len(dataset.columns)
        total += sum(many * nodes(computed.expression) for computed in dataset.computed)

    def drawn(block: object) -> tuple[int, int]:
        """(values, bytes of text) a block computes and writes."""
        if isinstance(block, ColumnsBlock):
            parts = [drawn(inner) for column in block.columns for inner in column]
            return sum(p[0] for p in parts), sum(p[1] for p in parts)
        name = getattr(block, "dataset", None)
        if name is None or name not in shapes:
            return 1, 0
        shape = shapes[name]
        # A figure over no row is still computed once.
        many = max(shape.rows, 1)
        if isinstance(block, FiguresBlock):
            return many * sum(_cost(report, name, item) for item in block.items), 0
        if isinstance(block, ChartBlock):
            if block.series is None:
                return many * 2, 0
            each = sum(_cost(report, name, figure) for figure in block.series)
            ordering = _cost(report, name, block.series[0]) if block.order.startswith("value_") else 0
            return many * (1 + each + ordering), shape.text.get(block.x, 0)
        if isinstance(block, TableBlock):
            if block.columns is not None:
                text = sum(shape.text.get(column, 0) for column in block.columns)
                return many * len(block.columns), text
            values = list(block.values or [])
            each = sum(_cost(report, name, figure) for figure in values)
            ordering = _cost(report, name, values[0]) if values and block.order.startswith("value_") else 0
            totals = each if block.totals else 0
            return many * (2 + each + totals + ordering), shape.text.get(block.group_by or "", 0)
        if isinstance(block, TimelineBlock):
            text = sum(shape.text.get(c, 0) for c in (block.date, block.title, block.text) if c is not None)
            return many * 3, text
        return 1, 0

    values, text = 0, 0
    for block in report.blocks:
        more, written = drawn(block)
        values += more
        text += written
    return total + values + -(-text // TEXT_BYTES_A_VALUE)


def refuse_if_heavy(report: Report, rows: Mapping[str, Sequence[Sequence[Any]]] | None = None) -> None:
    """`ReportRefusedError` with the sentence a model reads when the report weighs more than `MAX_VALUES`."""
    heavy = weight(report, rows)
    if heavy > MAX_VALUES:
        raise ReportRefusedError(
            [
                f"The report would compute about {heavy:,} values, more than the {MAX_VALUES:,} a report "
                "may: show fewer rows or columns, group them in a table or a chart, or write shorter "
                "expressions and texts."
            ]
        )


# ── The budget, while ────────────────────────────────────────────────────────────────────────────────────


class Budget:
    """The operations left to one resolution; `spend` refuses past them."""

    def __init__(self, operations: int) -> None:
        self.left = operations

    def spend(self, operations: int) -> None:
        self.left -= operations
        if self.left < 0:
            raise ReportRefusedError(
                [
                    f"The report takes more than {MAX_OPERATIONS:,} operations to compute: show fewer rows, "
                    "or write shorter expressions."
                ]
            )


_BUDGET: ContextVar[Budget | None] = ContextVar("report_budget", default=None)


def spend(operations: int) -> None:
    """Counts operations against the resolution under way; nothing outside one."""
    budget = _BUDGET.get()
    if budget is not None:
        budget.spend(operations)


@contextmanager
def budgeted(operations: int = MAX_OPERATIONS) -> Iterator[Budget]:
    """A budget for what runs inside, in this thread or task."""
    budget = Budget(operations)
    token = _BUDGET.set(budget)
    try:
        yield budget
    finally:
        _BUDGET.reset(token)
