# SPDX-License-Identifier: Apache-2.0
"""A report: an artifact the platform draws from data (ADR 0309 §2, S97-05).

One JSON document, `report.schema.json`: a layout, a title, the parameters a person stated, named datasets
with typed columns and units, and blocks of a closed catalogue (version 1) that name a dataset and its
columns. No block holds a number: a figure is an aggregate of a dataset, or a measure over aggregates, and
the platform computes it. A derived value is an expression of a tiny grammar (a computed column over one
row, a measure over aggregates), never code; the grammar is in the schema's description.

These models check the structure, as the schema does. That what a block or an expression names exists, and
that types and units agree, is checked by `tranibor_core.report.check_report`, which needs the whole
document; the figures are computed by `tranibor_core.report.resolve_report`.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .workflow import Strict

#: The version of the report type and of its block catalogue.
REPORT_VERSION = 1
#: A name an expression or a block can say without quoting.
REPORT_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
#: A relative path of the run's files: no leading slash, and no part that starts with a dot (so no `..`).
REPORT_FILE_PATTERN = r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*(/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*$"
#: The rows a dataset may hold inline.
REPORT_MAX_ROWS = 5000
#: The longest text a cell holds (S97-06's security review): a cell is a value a table shows, not a
#: document, and a page writes each cell once for every block that shows it.
REPORT_MAX_CELL_LENGTH = 1000

ReportName = Annotated[str, Field(pattern=REPORT_NAME_PATTERN)]
ReportUnit = Annotated[str, Field(min_length=1, max_length=24)]
ReportExpression = Annotated[str, Field(min_length=1, max_length=500)]
ReportFormat = Literal["number", "integer", "percent"]
ColumnType = Literal["text", "number", "integer", "date", "boolean"]
ComputedType = Literal["text", "number", "integer", "boolean"]
Aggregate = Literal["sum", "mean", "count", "min", "max", "first", "last"]
GroupOrder = Literal["rows", "label", "value_asc", "value_desc"]
ChartKind = Literal["bar", "line", "area", "stacked", "doughnut", "scatter"]
Cell = Annotated[str, Field(max_length=REPORT_MAX_CELL_LENGTH)] | int | float | bool | None

_Label = Annotated[str, Field(min_length=1, max_length=120)]
_Title = Annotated[str, Field(min_length=1, max_length=200)]


class ReportParameter(Strict):
    name: ReportName
    value: float
    unit: ReportUnit | None = None
    label: _Title


class ReportColumn(Strict):
    name: ReportName
    type: ColumnType
    unit: ReportUnit | None = None
    label: _Label | None = None


class ReportComputed(Strict):
    name: ReportName
    type: ComputedType = "number"
    unit: ReportUnit | None = None
    label: _Label | None = None
    expression: ReportExpression


class ReportMeasure(Strict):
    name: ReportName
    label: _Label | None = None
    unit: ReportUnit | None = None
    format: ReportFormat | None = None
    expression: ReportExpression


class ReportFile(Strict):
    path: str = Field(pattern=REPORT_FILE_PATTERN, max_length=200)


class ReportDataset(Strict):
    name: ReportName
    label: _Label | None = None
    columns: list[ReportColumn] = Field(min_length=1, max_length=64)
    rows: list[list[Cell]] | None = Field(default=None, max_length=REPORT_MAX_ROWS)
    file: ReportFile | None = None
    union: list[ReportName] | None = Field(default=None, min_length=2, max_length=8)
    computed: list[ReportComputed] = Field(default_factory=list, max_length=32)
    measures: list[ReportMeasure] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def _one_source(self) -> ReportDataset:
        sources = [s for s in (self.rows, self.file, self.union) if s is not None]
        if len(sources) != 1:
            raise ValueError(f"dataset {self.name} takes its rows from exactly one of rows, file or union")
        for row in self.rows or []:
            if len(row) > 64:
                raise ValueError(f"dataset {self.name} has a row of more than 64 cells")
        return self


class AggregateValue(Strict):
    aggregate: Aggregate
    column: ReportName | None = None

    @model_validator(mode="after")
    def _column_unless_count(self) -> AggregateValue:
        if self.aggregate == "count" and self.column is not None:
            raise ValueError("count counts rows and names no column")
        if self.aggregate != "count" and self.column is None:
            raise ValueError(f"{self.aggregate} names the column it aggregates")
        return self


class MeasureValue(Strict):
    measure: ReportName


class ParameterValue(Strict):
    parameter: ReportName


ReportValue = AggregateValue | MeasureValue | ParameterValue


class ReportFigure(Strict):
    label: _Label
    value: ReportValue
    unit: ReportUnit | None = None
    format: ReportFormat | None = None
    decimals: int | None = Field(default=None, ge=0, le=6)


class HeadingBlock(Strict):
    type: Literal["heading"]
    text: _Title
    level: Literal[1, 2, 3] = 2


class TextBlock(Strict):
    type: Literal["text"]
    markdown: str = Field(min_length=1, max_length=20000)


class FiguresBlock(Strict):
    type: Literal["figures"]
    dataset: ReportName
    items: list[ReportFigure] = Field(min_length=1, max_length=8)


class ChartBlock(Strict):
    type: Literal["chart"]
    kind: ChartKind
    dataset: ReportName
    title: _Title | None = None
    x: ReportName
    y: ReportName | None = None
    series: list[ReportFigure] | None = Field(default=None, min_length=1, max_length=8)
    order: GroupOrder = "rows"
    show_table: bool = False

    @model_validator(mode="after")
    def _shape_of_kind(self) -> ChartBlock:
        if self.kind == "scatter" and (self.y is None or self.series is not None):
            raise ValueError("a scatter names `y` and no series: one point per row")
        if self.kind != "scatter" and (self.series is None or self.y is not None):
            raise ValueError(f"a {self.kind} chart names its series and no `y`")
        return self


class TableSort(Strict):
    column: ReportName
    direction: Literal["asc", "desc"] = "asc"


class TableBlock(Strict):
    type: Literal["table"]
    dataset: ReportName
    title: _Title | None = None
    columns: list[ReportName] | None = Field(default=None, min_length=1, max_length=64)
    sort: TableSort | None = None
    group_by: ReportName | None = None
    values: list[ReportFigure] | None = Field(default=None, min_length=1, max_length=16)
    order: GroupOrder = "rows"
    totals: bool = False
    page_size: int = Field(default=25, ge=5, le=200)

    @model_validator(mode="after")
    def _rows_or_groups(self) -> TableBlock:
        rows = self.columns is not None
        groups = self.group_by is not None and self.values is not None
        if rows == groups:
            raise ValueError("a table names either its columns, or `group_by` and its values")
        return self


class CalloutBlock(Strict):
    type: Literal["callout"]
    tone: Literal["info", "success", "warning", "danger"] = "info"
    title: _Title | None = None
    markdown: str = Field(min_length=1, max_length=4000)


class TimelineBlock(Strict):
    type: Literal["timeline"]
    dataset: ReportName
    date: ReportName
    title: ReportName
    text: ReportName | None = None


class DividerBlock(Strict):
    type: Literal["divider"]


InnerBlock = Annotated[
    HeadingBlock
    | TextBlock
    | FiguresBlock
    | ChartBlock
    | TableBlock
    | CalloutBlock
    | TimelineBlock
    | DividerBlock,
    Field(discriminator="type"),
]


class ColumnsBlock(Strict):
    type: Literal["columns"]
    columns: list[Annotated[list[InnerBlock], Field(min_length=1, max_length=20)]] = Field(
        min_length=2, max_length=4
    )


ReportBlock = Annotated[
    HeadingBlock
    | TextBlock
    | FiguresBlock
    | ChartBlock
    | TableBlock
    | CalloutBlock
    | TimelineBlock
    | ColumnsBlock
    | DividerBlock,
    Field(discriminator="type"),
]


class Report(Strict):
    version: Literal[1]
    layout: Literal["document", "slides"]
    title: _Title
    parameters: list[ReportParameter] = Field(default_factory=list, max_length=32)
    datasets: list[ReportDataset] = Field(max_length=16)
    blocks: list[ReportBlock] = Field(min_length=1, max_length=200)
