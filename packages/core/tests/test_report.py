"""A report's check and its figures (ADR 0309 §2, S97-05).

The examples of the contract are the corpus cases of PLAN-2026-12-17-artifact-corpus (C01, C02, C04, C11, C12)
on their invented inputs; the figures asserted here are the ones the corpus writes as a right answer. A name
that does not exist is refused with a sentence that says which (acceptance 3); a figure is computed, and a
measure that types a number is refused (acceptance 2).
"""

from __future__ import annotations

import copy
import json
from decimal import Decimal
from typing import Any

import pytest
import tranibor_contracts as contracts
from tranibor_core.report import (
    ExpressionError,
    ReportRefusedError,
    ResolvedChart,
    ResolvedColumns,
    ResolvedFigures,
    ResolvedReport,
    ResolvedTable,
    ResolvedTimeline,
    check_report,
    parse,
    resolve_report,
)


def _example(name: str) -> dict[str, Any]:
    with (contracts.schemas_dir() / "examples" / f"report.{name}.example.json").open(encoding="utf-8") as fh:
        loaded: dict[str, Any] = json.load(fh)
    return loaded


def _figures(resolved: ResolvedReport, index: int) -> dict[str, Decimal | None]:
    block = resolved.blocks[index]
    assert isinstance(block, ResolvedFigures)
    return {f.label: f.value for f in block.items}


def _refusal(document: dict[str, Any]) -> str:
    with pytest.raises(ReportRefusedError) as caught:
        check_report(document)
    return " ".join(caught.value.problems)


# ── The corpus cases, figure by figure ────────────────────────────────────────────────────────────────────


def test_c01_the_margin_by_grade_its_total_and_its_rate() -> None:
    resolved = resolve_report(_example("margin-by-grade"))
    figures = _figures(resolved, 1)
    assert figures["Total margin"] == Decimal(121450)
    assert figures["Revenue"] == Decimal(397140)
    assert figures["People"] == 10
    rate = figures["Margin rate"]
    assert rate is not None and round(rate * 100, 1) == Decimal("30.6")
    chart = resolved.blocks[2]
    assert isinstance(chart, ResolvedChart)
    assert dict(zip(chart.categories, chart.series[0].values, strict=True)) == {
        "Junior": 26250,
        "Confirmed": 38430,
        "Senior": 45570,
        "Manager": 11200,
    }
    table = resolved.blocks[3]
    assert isinstance(table, ResolvedTable)
    assert [r[2] for r in table.rows] == [26250, 38430, 45570, 11200]
    # The total row is computed over all rows: the rate is the total's, not a sum of the grades' rates.
    assert table.totals is not None and table.totals[0] is None
    assert table.totals[2] == 121450 and table.totals[3] == rate
    assert chart.series[0].unit == "EUR" and resolved.blocks[1].items[2].format == "percent"  # type: ignore[union-attr]


def test_c02_two_currencies_converted_once_at_the_stated_rate() -> None:
    resolved = resolve_report(_example("two-currencies"))
    figures = _figures(resolved, 2)
    assert figures["Margin"] == Decimal("149822.50")  # exact, not a float's 149822.49999…
    assert figures["Revenue"] == Decimal("488458.50")
    assert figures["Rate used"] == Decimal("1.17")
    table = resolved.blocks[3]
    assert isinstance(table, ResolvedTable)
    assert [(r[0], r[2]) for r in table.rows] == [("FR", 121450), ("UK", Decimal("28372.50"))]
    assert [c.unit for c in table.columns[1:3]] == ["EUR", "EUR"]


def test_c02_a_union_that_mixes_two_currencies_in_one_column_is_refused() -> None:
    document = _example("two-currencies")
    # The pounds column, not its conversion, taken into the euros column.
    document["datasets"][1]["computed"][1]["name"] = "margin_gbp"
    document["datasets"][1]["computed"][1]["unit"] = "GBP"
    document["datasets"][1]["computed"][1]["expression"] = "(day_rate_gbp - daily_cost_gbp) * days_billed"
    document["datasets"][1]["computed"].append(
        {"name": "margin_eur", "unit": "GBP", "expression": "margin_gbp"}
    )
    sentence = _refusal(document)
    assert "The column `margin_eur` of `both` is in EUR, but `united_kingdom` holds it in GBP" in sentence


def test_an_expression_that_adds_two_currencies_is_refused() -> None:
    document = _example("two-currencies")
    document["datasets"][1]["computed"].append(
        {"name": "wrong", "unit": "EUR", "expression": "day_rate_gbp + revenue_eur"}
    )
    assert "adds GBP and EUR: convert one of them first" in _refusal(document)


def test_c04_tickets_counted_by_status_and_by_person() -> None:
    resolved = resolve_report(_example("tickets-by-status"))
    assert _figures(resolved, 1) == {"Tickets": 12}
    columns = resolved.blocks[2]
    assert isinstance(columns, ResolvedColumns)
    by_status, by_person = columns.columns[0][0], columns.columns[1][0]
    assert isinstance(by_status, ResolvedChart) and isinstance(by_person, ResolvedChart)
    assert dict(zip(by_status.categories, by_status.series[0].values, strict=True)) == {
        "Open": 3,
        "In progress": 3,
        "Waiting": 2,
        "Done": 4,
    }
    assert by_person.categories == ("Ada", "Bram", "Chloe")  # value_desc
    assert by_person.series[0].values == (5, 4, 3)
    assert by_person.series[0].format == "integer"
    table = resolved.blocks[4]
    assert isinstance(table, ResolvedTable) and len(table.rows) == 12 and table.rows[0][0] == "OPS-101"


def test_c11_two_scenarios_side_by_side_and_their_difference_computed() -> None:
    resolved = resolve_report(_example("two-scenarios"))
    columns = resolved.blocks[1]
    assert isinstance(columns, ResolvedColumns)
    shown = {}
    for column in columns.columns:
        block = column[0]
        assert isinstance(block, ResolvedFigures)
        shown.update({f.label: f.value for f in block.items})
    assert shown["Scenario A"] == 121450
    assert shown["Scenario B"] == 131640
    assert shown["Difference"] == 10190
    table = resolved.blocks[3]
    assert isinstance(table, ResolvedTable) and table.totals == (None, 121450, 131640, 10190)
    assert [r[3] for r in table.rows] == [Decimal("4255"), Decimal("5935"), 0, 0]


def test_c12_a_trend_over_twelve_months() -> None:
    resolved = resolve_report(_example("monthly-trend"))
    figures = _figures(resolved, 1)
    assert figures["Last month"] == 137
    assert figures["Change over the year"] == -45
    change = figures["Change, in percent"]
    assert change is not None and round(change * 100, 1) == Decimal("-24.7")
    chart = resolved.blocks[2]
    assert isinstance(chart, ResolvedChart) and chart.block.kind == "line"
    assert (
        len(chart.categories) == 12 and chart.categories[0] == "2026-01" and chart.categories[-1] == "2026-12"
    )
    assert chart.series[0].values[-1] == 137 and chart.x.label == "Month"


# ── A name that does not exist is refused with a sentence that says which (acceptance 3) ─────────────────


def test_a_block_that_names_an_unknown_dataset_is_refused_and_the_sentence_says_which() -> None:
    document = _example("margin-by-grade")
    document["blocks"][2]["dataset"] = "sales"
    sentence = _refusal(document)
    assert "Block 3 (chart) names the dataset `sales`, which the report does not define" in sentence
    assert "its datasets are `people`" in sentence


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            lambda d: d["blocks"][2].update(x="grad"),
            "Block 3 (chart) names the column `grad` of the dataset `people`",
        ),
        (
            lambda d: d["blocks"][1]["items"][0]["value"].update(column="marign"),
            "Block 2 (figures) names the column `marign` of the dataset `people`",
        ),
        (lambda d: d["blocks"][3].update(group_by="level"), "Block 4 (table) names the column `level`"),
        (
            lambda d: d["blocks"][3]["values"][2]["value"].update(measure="rate"),
            "Block 4 (table) names the measure `rate`, which the dataset `people` does not define; its "
            "measures are `margin_rate`",
        ),
        (
            lambda d: d["blocks"][1]["items"].append({"label": "Rate", "value": {"parameter": "gbp_eur"}}),
            "Block 2 (figures) names the parameter `gbp_eur`, which the report does not state",
        ),
        (
            lambda d: d["datasets"][0]["computed"][1].update(
                expression="(day_rate - daily_cots) * days_billed"
            ),
            "The computed column `margin` of the dataset `people` names `daily_cots`, which is neither a "
            "column",
        ),
        (
            lambda d: d["datasets"][0]["measures"][0].update(expression="sum(margin) / sum(turnover)"),
            "The measure `margin_rate` of the dataset `people` aggregates `turnover`, which the dataset "
            "`people` has no column of",
        ),
    ],
)
def test_a_block_or_an_expression_that_names_an_unknown_column_is_refused_and_the_sentence_says_which(
    change: Any, expected: str
) -> None:
    document = _example("margin-by-grade")
    change(document)
    sentence = _refusal(document)
    assert expected in sentence
    assert (
        "its columns are `name`, `grade`, `day_rate`" in sentence
        or "measure" in expected
        or "parameter" in expected
    )


def test_a_name_inside_columns_is_located_by_its_column() -> None:
    document = _example("tickets-by-status")
    document["blocks"][2]["columns"][1][0]["x"] = "owner"
    sentence = _refusal(document)
    assert (
        "Block 3 (columns), column 2, block 1 (chart) names the column `owner` of the dataset `tickets`"
        in sentence
    )


def test_a_union_of_an_unknown_dataset_is_refused() -> None:
    document = _example("two-currencies")
    document["datasets"][2]["union"] = ["france", "uk"]
    assert "The dataset `both` unites `uk`, which the report does not define" in _refusal(document)


def test_a_union_takes_only_columns_its_sources_have() -> None:
    document = _example("two-currencies")
    document["datasets"][2]["columns"].append({"name": "bonus", "type": "number", "unit": "EUR"})
    assert "takes the column `bonus` from `france`, which has no such column" in _refusal(document)


def test_resolving_an_unchecked_report_refuses_it_too() -> None:
    document = _example("margin-by-grade")
    document["blocks"][2]["x"] = "grad"
    with pytest.raises(ReportRefusedError, match="names the column `grad`"):
        resolve_report(document)


def test_a_structural_refusal_is_a_sentence_with_its_place() -> None:
    document = _example("margin-by-grade")
    document["blocks"][1]["items"][0]["value"] = 121450
    sentence = _refusal(document)
    assert sentence.startswith("At `blocks.1.figures.items.0.value")


# ── A figure is computed, never typed (acceptance 2) ─────────────────────────────────────────────────────


def test_a_measure_that_types_a_number_is_refused() -> None:
    document = _example("margin-by-grade")
    document["datasets"][0]["measures"].append({"name": "padded", "expression": "sum(margin) + 5000"})
    assert "The measure `padded` of the dataset `people` types the number 5000" in _refusal(document)


def test_a_measure_names_a_column_only_inside_an_aggregate() -> None:
    document = _example("margin-by-grade")
    document["datasets"][0]["measures"].append({"name": "raw", "expression": "margin"})
    assert "names the column `margin` outside an aggregate" in _refusal(document)


def test_a_computed_column_that_names_no_column_is_refused() -> None:
    document = _example("margin-by-grade")
    document["datasets"][0]["computed"].append({"name": "total", "expression": "121450"})
    assert "The computed column `total` of the dataset `people` names no column" in _refusal(document)


def test_an_aggregate_belongs_to_a_measure() -> None:
    document = _example("margin-by-grade")
    document["datasets"][0]["computed"].append({"name": "share", "expression": "margin / sum(margin)"})
    assert "calls `sum`: an aggregate belongs to a measure" in _refusal(document)


# ── Everything else the check refuses ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("__import__('os')", "calls `__import__`, which the grammar does not have"),
        ("day_rate.real", "`.` at position 9 is not part of the grammar"),
        ("day_rate * ", "the expression ends where a value was expected"),
        ("(" * 40 + "day_rate" + ")" * 40, "nests deeper than 32 levels"),
        ("grade * 2", "applies `*` to a text"),
        ("if(grade, 1, 2)", "applies `if` to a text"),
        ("if(grade == 'Junior', 1, 'x')", "has an `if` that yields a number or a text"),
        ("day_rate == 'high'", "compares a number with a text"),
        ("grade in (1, 2)", "looks for a text among numbers"),
        ("margin_b", "names `margin_b`, which is neither a column"),
        ("revenue", "names `revenue`, which is computed after it"),
        ("x2", "names itself"),
        ("round(day_rate)", "calls `round` with a value and a number of digits"),
        ("abs(day_rate, 1)", "calls `abs` with one value"),
        ("if(grade == 'Junior', 1)", "calls `if` with a condition, a value and another value"),
        ("not day_rate", "applies `not` to a number"),
        ("day_rate and grade", "applies `and` to a number"),
        ("true < false", "names `true`"),
        ("day_rate in", "`(` was expected, not the end"),
        ("day_rate in (grade)", "`in` lists numbers or texts, not `grade`"),
        ("day_rate day_rate", "does not continue the expression"),
        ("and", "is a word of the grammar"),
        ("", "String should have at least 1 character"),
        ("   ", "the expression is empty"),
        (")", "is not where a value starts"),
    ],
)
def test_an_expression_out_of_the_grammar_or_of_its_types_is_refused(expression: str, expected: str) -> None:
    document = _example("margin-by-grade")
    document["datasets"][0]["computed"].insert(0, {"name": "x2", "expression": expression})
    assert expected in _refusal(document)


def test_a_computed_column_s_declared_type_and_unit_must_match_its_expression() -> None:
    document = _example("margin-by-grade")
    document["datasets"][0]["computed"].append({"name": "band", "type": "text", "expression": "day_rate * 2"})
    document["datasets"][0]["computed"].append(
        {"name": "cost", "unit": "GBP", "expression": "daily_cost + 0"}
    )
    sentence = _refusal(document)
    assert "`band` of the dataset `people` is declared text but its expression yields a number" in sentence
    assert "`cost` of the dataset `people` is declared in GBP but its expression is in EUR" in sentence


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            lambda d: d["datasets"][0]["rows"][2].append(1),
            "Row 3 of the dataset `people` has 6 cells for 5 columns",
        ),
        (
            lambda d: d["datasets"][0]["rows"][0].__setitem__(2, "520"),
            "Row 1 of the dataset `people`: the column `day_rate` holds numbers, not '520'",
        ),
        (
            lambda d: d["datasets"][0]["rows"][0].__setitem__(4, 58.5),
            "the column `days_billed` holds whole numbers",
        ),
        (lambda d: d["datasets"][0]["rows"][0].__setitem__(0, 7), "the column `name` holds texts"),
        (
            lambda d: d["datasets"].append(copy.deepcopy(d["datasets"][0])),
            "defines the dataset `people` twice",
        ),
        (lambda d: d["datasets"][0]["columns"][1].update(name="name"), "has two columns named `name`"),
        (lambda d: d["datasets"][0]["columns"][1].update(name="in"), "`in` is a word of the expressions"),
        (
            lambda d: d.update(parameters=[{"name": "grade", "value": 1, "label": "g"}]),
            "`grade` names both a column of the dataset `people` and a parameter",
        ),
        (
            lambda d: d["blocks"][2].update(kind="doughnut", series=d["blocks"][3]["values"]),
            "a doughnut has one",
        ),
        (
            lambda d: d["blocks"][1]["items"].append(
                {"label": "x", "value": {"aggregate": "sum", "column": "grade"}}
            ),
            "shows the sum of `grade`, which holds texts, not numbers",
        ),
        (
            lambda d: d.update(layout="slides", blocks=d["blocks"][1:]),
            "A report in slides starts with a heading of level 1",
        ),
        (
            lambda d: d["blocks"].append(
                {"type": "timeline", "dataset": "people", "date": "grade", "title": "name"}
            ),
            "orders its entries by `grade`, which holds texts, not dates",
        ),
        (
            lambda d: d["blocks"].append(
                {"type": "chart", "kind": "scatter", "dataset": "people", "x": "grade", "y": "margin"}
            ),
            "draws `grade` on an axis of a scatter",
        ),
        (
            lambda d: d["datasets"][0]["measures"].append(
                {"name": "margin_rate", "expression": "sum(margin)"}
            ),
            "defines the measure `margin_rate` twice",
        ),
        (
            lambda d: d["datasets"][0]["measures"].append({"name": "m", "expression": "sum(grade)"}),
            "aggregates `grade`, which holds texts",
        ),
        (
            lambda d: d["datasets"][0]["measures"].append({"name": "m", "expression": "count(margin)"}),
            "count() counts the rows",
        ),
        (
            lambda d: d["datasets"][0]["measures"].append({"name": "m", "expression": "sum(margin * 2)"}),
            "compute a column first",
        ),
        (
            lambda d: d["datasets"][0]["measures"].append(
                {"name": "m", "expression": "sum(margin) > sum(revenue)"}
            ),
            "yields a boolean: a measure is a number",
        ),
        (
            lambda d: d["datasets"][0]["measures"].append({"name": "m", "expression": "sum("}),
            "is not an expression of the grammar",
        ),
    ],
)
def test_the_check_refuses_with_a_sentence(change: Any, expected: str) -> None:
    document = _example("margin-by-grade")
    change(document)
    assert expected in _refusal(document)


def test_a_refusal_holds_twenty_sentences_and_counts_the_rest() -> None:
    document = _example("tickets-by-status")
    document["blocks"] = [
        {"type": "figures", "dataset": f"d{i}", "items": [{"label": "n", "value": {"aggregate": "count"}}]}
        for i in range(25)
    ]
    with pytest.raises(ReportRefusedError) as caught:
        check_report(document)
    assert len(caught.value.problems) == 21 and caught.value.problems[-1] == "And 5 more."


def test_a_union_of_a_union_is_refused() -> None:
    document = _example("two-currencies")
    document["datasets"].append(
        {
            "name": "again",
            "union": ["both", "france"],
            "columns": [{"name": "margin_eur", "type": "number", "unit": "EUR"}],
        }
    )
    assert "unites `both`, which is itself a union" in _refusal(document)


# ── How figures are computed ─────────────────────────────────────────────────────────────────────────────


def _small(rows: list[list[Any]], blocks: list[dict[str, Any]], **dataset: Any) -> dict[str, Any]:
    return {
        "version": 1,
        "layout": "document",
        "title": "t",
        "datasets": [
            {
                "name": "d",
                "columns": [
                    {"name": "when", "type": "date"},
                    {"name": "who", "type": "text"},
                    {"name": "n", "type": "number"},
                    {"name": "ok", "type": "boolean"},
                ],
                "rows": rows,
                **dataset,
            }
        ],
        "blocks": blocks,
    }


def test_nulls_and_a_division_by_zero_give_no_value_and_are_skipped_by_aggregates() -> None:
    document = _small(
        [["2026-01", "a", 0, True], ["2026-02", "b", None, False], ["2026-03", None, 4, None]],
        [
            {
                "type": "figures",
                "dataset": "d",
                "items": [
                    {"label": "sum", "value": {"aggregate": "sum", "column": "n"}},
                    {"label": "mean", "value": {"aggregate": "mean", "column": "n"}},
                    {"label": "min", "value": {"aggregate": "min", "column": "n"}},
                    {"label": "max", "value": {"aggregate": "max", "column": "n"}},
                    {"label": "first", "value": {"aggregate": "first", "column": "n"}},
                    {"label": "inverse", "value": {"aggregate": "sum", "column": "inverse"}},
                    {"label": "nothing", "value": {"measure": "nothing"}},
                ],
            }
        ],
        computed=[{"name": "inverse", "expression": "if(ok and not (who == 'b'), round(1 / n, 2), abs(-n))"}],
        measures=[{"name": "nothing", "expression": "mean(inverse) / min(n)"}],
    )
    figures = _figures(resolve_report(document), 0)
    assert figures == {
        "sum": 4,
        "mean": 2,
        "min": 0,
        "max": 4,
        "first": 0,
        "inverse": 4,  # 1/0 is null, the null row's abs(-null) is null, the third row is abs(-4)
        "nothing": None,  # divided by min(n) = 0
    }


def test_groups_follow_their_order_and_a_table_sorts_its_rows() -> None:
    document = _small(
        [
            ["2026-03", "b", 1, True],
            ["2026-01", "a", 5, True],
            ["2026-02", "b", 2, False],
            [None, None, 3, True],
        ],
        [
            {
                "type": "chart",
                "kind": "bar",
                "dataset": "d",
                "x": "who",
                "order": "label",
                "series": [{"label": "n", "value": {"aggregate": "sum", "column": "n"}}],
            },
            {
                "type": "chart",
                "kind": "stacked",
                "dataset": "d",
                "x": "who",
                "order": "value_asc",
                "series": [{"label": "n", "value": {"aggregate": "max", "column": "n"}}],
            },
            {
                "type": "table",
                "dataset": "d",
                "columns": ["when", "n"],
                "sort": {"column": "when", "direction": "desc"},
            },
            {"type": "timeline", "dataset": "d", "date": "when", "title": "who", "text": "who"},
            {"type": "chart", "kind": "scatter", "dataset": "d", "x": "n", "y": "n"},
            {"type": "callout", "markdown": "kept as written"},
        ],
    )
    resolved = resolve_report(document)
    by_label, by_value, table, timeline, scatter, callout = resolved.blocks
    assert isinstance(by_label, ResolvedChart) and by_label.categories == ("a", "b", None)
    assert by_label.series[0].values == (5, 3, 3)
    assert isinstance(by_value, ResolvedChart) and by_value.categories == ("b", None, "a")
    assert isinstance(table, ResolvedTable) and [r[0] for r in table.rows] == [
        "2026-03",
        "2026-02",
        "2026-01",
        None,
    ]
    assert isinstance(timeline, ResolvedTimeline) and [e.date for e in timeline.entries] == [
        "2026-01",
        "2026-02",
        "2026-03",
        None,
    ]
    assert isinstance(scatter, ResolvedChart) and scatter.points == ((1, 1), (5, 5), (2, 2), (3, 3))
    assert type(callout).__name__ == "ResolvedText"


def test_the_rows_of_a_file_of_the_run_are_read_by_the_caller_and_checked() -> None:
    document = _small(
        [],
        [
            {
                "type": "figures",
                "dataset": "d",
                "items": [{"label": "n", "value": {"aggregate": "sum", "column": "n"}}],
            }
        ],
    )
    del document["datasets"][0]["rows"]
    document["datasets"][0]["file"] = {"path": "outputs/d.csv"}
    with pytest.raises(ReportRefusedError, match="are in a file, and none was read"):
        resolve_report(document)
    read: list[tuple[str, str]] = []

    def load(dataset: str, path: str) -> list[list[Any]]:
        read.append((dataset, path))
        return [["2026-01", "a", "1.5", "true"], ["2026-02", "", " 2 ", "FALSE"], ["2026", "c", "", ""]]

    assert _figures(resolve_report(document, load_rows=load), 0) == {"n": Decimal("3.5")}
    assert read == [("d", "outputs/d.csv")]
    with pytest.raises(ReportRefusedError, match="the column `n` holds numbers, not 'many'"):
        resolve_report(document, load_rows=lambda *_: [["2026-01", "a", "many", "true"]])
    with pytest.raises(ReportRefusedError, match="has 2 cells for 4 columns"):
        resolve_report(document, load_rows=lambda *_: [["2026-01", "a"]])
    with pytest.raises(ReportRefusedError, match="holds dates written YYYY"):
        resolve_report(document, load_rows=lambda *_: [["January", "a", "1", "true"]])
    with pytest.raises(ReportRefusedError, match="holds true or false"):
        resolve_report(document, load_rows=lambda *_: [["2026-01", "a", "1", "maybe"]])


def test_an_integer_computed_column_is_whole() -> None:
    document = _small(
        [["2026-01", "a", 2.6, True]],
        [{"type": "table", "dataset": "d", "columns": ["whole"]}],
        computed=[{"name": "whole", "type": "integer", "expression": "n"}],
    )
    table = resolve_report(document).blocks[0]
    assert isinstance(table, ResolvedTable) and table.rows == ((Decimal(3),),)


def test_the_grammar_parses_precedence_and_never_evaluates_python() -> None:
    tree = parse("a + b * c > 2 and not d in ('x', \"y\") or e")
    assert type(tree).__name__ == "Logic"
    for text in ("1 +", "a b", "f(", "'open"):
        with pytest.raises(ExpressionError):
            parse(text)
