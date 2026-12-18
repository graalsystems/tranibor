"""The `report` contract (ADR 0309 §2, S97-05): blocks of a closed catalogue over named datasets.

The schema and the Python model must accept the same reports and refuse the same ones: every example (the
corpus cases C01, C02, C04, C11 and C12 of PLAN-2026-12-17-artifact-corpus, with their invented figures) is
read by both, and each refusal below is asserted on both. What needs the whole document (a name that does not
exist) is `tranibor_core.report.check_report`'s, tested in `packages/core/tests/test_report.py`.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError
from tranibor_contracts import report as model

EXAMPLES = [
    "report.margin-by-grade.example.json",
    "report.two-currencies.example.json",
    "report.tickets-by-status.example.json",
    "report.two-scenarios.example.json",
    "report.monthly-trend.example.json",
]


def _schema() -> dict[str, Any]:
    return contracts.load_schema("report.schema.json")


def _validator() -> Draft202012Validator:
    return Draft202012Validator(_schema())


def _example(name: str) -> dict[str, Any]:
    with (contracts.schemas_dir() / "examples" / name).open(encoding="utf-8") as fh:
        loaded: dict[str, Any] = json.load(fh)
    return loaded


def _both_refuse(document: dict[str, Any]) -> None:
    errors = list(_validator().iter_errors(document))
    assert errors, "the schema accepted it"
    with pytest.raises(ValidationError):
        model.Report.model_validate(document)


def test_the_schema_is_declared_and_is_a_valid_schema() -> None:
    assert "report.schema.json" in contracts.SCHEMA_FILES
    Draft202012Validator.check_schema(_schema())


@pytest.mark.parametrize("example", EXAMPLES)
def test_each_corpus_report_is_accepted_by_the_schema_and_the_model(example: str) -> None:
    raw = _example(example)
    errors = sorted(_validator().iter_errors(raw), key=lambda e: list(e.path))
    assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors)
    dumped = model.Report.model_validate(raw).model_dump(mode="json", exclude_none=True)
    assert set(raw) <= set(dumped)
    assert dumped["blocks"][0] == {**raw["blocks"][0], **dumped["blocks"][0]}


#: Each node of the schema and the model that reads it: their fields must be the same.
_NODES: list[tuple[str, type[BaseModel]]] = [
    ("parameter", model.ReportParameter),
    ("column", model.ReportColumn),
    ("computed", model.ReportComputed),
    ("measure", model.ReportMeasure),
    ("file", model.ReportFile),
    ("dataset", model.ReportDataset),
    ("aggregateValue", model.AggregateValue),
    ("measureValue", model.MeasureValue),
    ("parameterValue", model.ParameterValue),
    ("figure", model.ReportFigure),
    ("headingBlock", model.HeadingBlock),
    ("textBlock", model.TextBlock),
    ("figuresBlock", model.FiguresBlock),
    ("chartBlock", model.ChartBlock),
    ("tableBlock", model.TableBlock),
    ("calloutBlock", model.CalloutBlock),
    ("timelineBlock", model.TimelineBlock),
    ("columnsBlock", model.ColumnsBlock),
    ("dividerBlock", model.DividerBlock),
]


@pytest.mark.parametrize(("node", "cls"), _NODES)
def test_each_node_of_the_schema_and_its_model_declare_the_same_fields(
    node: str, cls: type[BaseModel]
) -> None:
    declared = set(_schema()["$defs"][node]["properties"])
    assert declared == set(cls.model_fields)


def test_the_report_and_its_model_declare_the_same_fields() -> None:
    assert set(_schema()["properties"]) == set(model.Report.model_fields)


def test_the_block_catalogue_is_closed_and_is_the_one_adr_0309_names() -> None:
    catalogue = {
        _schema()["$defs"][ref["$ref"].rsplit("/", 1)[-1]]["properties"]["type"]["const"]
        for ref in _schema()["$defs"]["block"]["oneOf"]
    }
    assert catalogue == {
        "heading",
        "text",
        "figures",
        "chart",
        "table",
        "callout",
        "timeline",
        "columns",
        "divider",
    }
    chart_kinds = set(_schema()["$defs"]["chartBlock"]["properties"]["kind"]["enum"])
    assert chart_kinds == {"bar", "line", "area", "stacked", "doughnut", "scatter"}
    document = _example(EXAMPLES[0])
    document["blocks"].append({"type": "html", "html": "<script>alert(1)</script>"})
    _both_refuse(document)


# ── A figure is computed, never typed (acceptance 2) ─────────────────────────────────────────────────────


def test_a_figure_that_types_its_number_is_refused_by_the_schema_and_the_model() -> None:
    document = _example(EXAMPLES[0])
    document["blocks"][1]["items"][0]["value"] = 121450
    _both_refuse(document)


def test_a_figure_with_a_number_beside_its_aggregate_is_refused() -> None:
    document = _example(EXAMPLES[0])
    document["blocks"][1]["items"][0]["value"] = {"aggregate": "sum", "column": "margin", "value": 121450}
    _both_refuse(document)
    document = _example(EXAMPLES[0])
    document["blocks"][1]["items"][0]["number"] = 121450
    _both_refuse(document)


def test_a_chart_series_with_typed_values_is_refused() -> None:
    document = _example(EXAMPLES[4])
    document["blocks"][2]["series"][0]["values"] = [182, 176]
    _both_refuse(document)


@pytest.mark.parametrize(
    "value",
    [
        {"aggregate": "sum"},  # an aggregate names its column
        {"aggregate": "count", "column": "margin"},  # count counts rows
        {"aggregate": "median", "column": "margin"},  # not in the list
        {"measure": "margin_rate", "parameter": "x"},  # one thing at a time
    ],
)
def test_an_aggregate_outside_the_list_or_without_its_column_is_refused(value: dict[str, Any]) -> None:
    document = _example(EXAMPLES[0])
    document["blocks"][1]["items"][0]["value"] = value
    _both_refuse(document)


# ── Shapes the two agree on ───────────────────────────────────────────────────────────────────────────────


def _with(example: str, change: Any) -> dict[str, Any]:
    document = copy.deepcopy(_example(example))
    change(document)
    return document


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["blocks"][2].update(kind="scatter"),  # a scatter names y, no series
        lambda d: d["blocks"][2].update(y="margin"),  # a bar has no y
        lambda d: d["blocks"][3].update(columns=["grade"]),  # a table: columns, or groups, not both
        lambda d: d["blocks"][3].pop("values"),  # groups need their values
        lambda d: d["datasets"][0].update(file={"path": "people.csv"}),  # rows from one source
        lambda d: d["datasets"][0].pop("rows"),  # and from at least one
        lambda d: d["datasets"][0].update(union=["people", "others"]),
        lambda d: d["blocks"][3].pop("group_by"),  # values without their groups
        lambda d: d["datasets"][0]["columns"][0].update(name="Person"),  # a name an expression can say
        lambda d: d.update(version=2),  # the catalogue this build knows
        lambda d: d.update(layout="page"),
    ],
)
def test_a_report_out_of_shape_is_refused_by_the_schema_and_the_model(change: Any) -> None:
    _both_refuse(_with(EXAMPLES[0], change))


@pytest.mark.parametrize("path", ["../secrets.csv", "/etc/passwd", "out/../../x.csv", ".hidden.csv"])
def test_a_file_outside_the_run_is_refused(path: str) -> None:
    def change(d: dict[str, Any]) -> None:
        d["datasets"][0].pop("rows")
        d["datasets"][0]["file"] = {"path": path}

    _both_refuse(_with(EXAMPLES[0], change))


def test_a_file_of_the_run_is_accepted_by_both() -> None:
    def change(d: dict[str, Any]) -> None:
        d["datasets"][0].pop("rows")
        d["datasets"][0]["file"] = {"path": "outputs/margins-q4.csv"}

    document = _with(EXAMPLES[0], change)
    assert not list(_validator().iter_errors(document))
    model.Report.model_validate(document)


def test_columns_hold_no_columns_block() -> None:
    def change(d: dict[str, Any]) -> None:
        d["blocks"][2]["columns"][0].append(
            {"type": "columns", "columns": [[{"type": "divider"}], [{"type": "divider"}]]}
        )

    _both_refuse(_with(EXAMPLES[2], change))


def test_a_text_cell_is_at_most_a_thousand_characters_for_both() -> None:
    """S97-06's security review: a page writes a cell once for every block that shows it, so a text cell is
    a value a table shows, not a document. 1,000 characters are read by both; one more is refused by both."""
    assert model.REPORT_MAX_CELL_LENGTH == 1000

    def cell(length: int) -> Any:
        return lambda d: d["datasets"][0]["rows"][0].__setitem__(0, "x" * length)

    document = _with(EXAMPLES[0], cell(1000))
    assert not list(_validator().iter_errors(document))
    model.Report.model_validate(document)
    _both_refuse(_with(EXAMPLES[0], cell(1001)))
