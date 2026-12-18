# SPDX-License-Identifier: Apache-2.0
"""A report's exports (S97-07, ADR 0309 §2 and §4): a deck with native charts, a document, a workbook.

The five reports are the contract's examples (S97-05), the corpus cases C01, C02, C04, C11 and C12 on
invented data; the figures asserted are the ones the corpus writes as a right answer. Each file is opened
again with the library that reads it: what is asserted is what a person finds when they open it.
"""

from __future__ import annotations

import copy
import datetime
import io
import json
import re
import zipfile
from decimal import Decimal
from typing import Any

import pytest
import tranibor_contracts as contracts
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from pptx.enum.chart import XL_CHART_TYPE
from tranibor_api.documents.errors import DocumentError
from tranibor_api.documents.report import export_report, export_report_in_child
from tranibor_api.documents.report_values import shown
from tranibor_core.report import ResolvedChart, ResolvedColumns, ResolvedReport, resolve_report

ACCENT = "0F766E"
EXAMPLES = ("margin-by-grade", "two-currencies", "tickets-by-status", "two-scenarios", "monthly-trend")
#: The figures each case must show, as a person reads them.
SHOWN = {
    "margin-by-grade": ["121,450 EUR", "30.6 %"],
    "two-currencies": ["149,822.50 EUR", "1.17 EUR/GBP"],
    "tickets-by-status": ["12"],
    "two-scenarios": ["121,450 EUR", "131,640 EUR", "10,190 EUR"],
    "monthly-trend": ["137 kEUR", "−45 kEUR"],
}
#: The same figures as the workbook holds them: values, by label.
VALUES: dict[str, dict[str, float]] = {
    "margin-by-grade": {"Total margin": 121450, "Revenue": 397140, "People": 10},
    "two-currencies": {"Margin": 149822.5, "Rate used": 1.17},
    "tickets-by-status": {"Tickets": 12},
    "two-scenarios": {"Scenario A": 121450, "Scenario B": 131640, "Difference": 10190},
    "monthly-trend": {"Last month": 137, "Change over the year": -45},
}
TICKETS = {"Open": 3, "In progress": 3, "Waiting": 2, "Done": 4}


def _example(name: str) -> dict[str, Any]:
    with (contracts.schemas_dir() / "examples" / f"report.{name}.example.json").open(encoding="utf-8") as fh:
        loaded: dict[str, Any] = json.load(fh)
    return loaded


def _deck(document: dict[str, Any], template: bytes | None = None) -> Any:
    return Presentation(io.BytesIO(export_report(document, "pptx", accent=ACCENT, template=template)))


def _deck_text(deck: Any) -> str:
    said: list[str] = []
    for slide in deck.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                said.append(shape.text_frame.text)
            if shape.has_table:
                said.extend(cell.text for row in shape.table.rows for cell in row.cells)
    return "\n".join(said)


def _charts(deck: Any) -> list[Any]:
    return [shape.chart for slide in deck.slides for shape in slide.shapes if shape.has_chart]


def _resolved_charts(blocks: Any) -> list[ResolvedChart]:
    found: list[ResolvedChart] = []
    for block in blocks:
        if isinstance(block, ResolvedChart):
            found.append(block)
        elif isinstance(block, ResolvedColumns):
            for column in block.columns:
                found.extend(_resolved_charts(column))
    return found


def _document_text(data: bytes) -> str:
    document = Document(io.BytesIO(data))
    said = [p.text for p in document.paragraphs]
    said.extend(cell.text for table in document.tables for row in table.rows for cell in row.cells)
    return "\n".join(said)


def _book(document: dict[str, Any]) -> Any:
    return load_workbook(io.BytesIO(export_report(document, "xlsx", accent=ACCENT)))


def _refused() -> dict[str, Any]:
    document = _example("margin-by-grade")
    document["blocks"][2]["dataset"] = "staff"
    return document


# ── The figures, in every format ──────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", EXAMPLES)
def test_the_deck_shows_each_cases_figures(name: str) -> None:
    said = _deck_text(_deck(_example(name)))
    for figure in SHOWN[name]:
        assert figure in said, figure


@pytest.mark.parametrize("name", EXAMPLES)
def test_the_document_shows_each_cases_figures(name: str) -> None:
    said = _document_text(export_report(_example(name), "docx", accent=ACCENT))
    for figure in SHOWN[name]:
        assert figure in said, figure


@pytest.mark.parametrize("name", EXAMPLES)
def test_the_workbook_holds_each_cases_figures_as_values(name: str) -> None:
    sheet = _book(_example(name))["Report"]
    held = {row[0]: row[1] for row in sheet.iter_rows(values_only=True) if row[0] is not None}
    for label, value in VALUES[name].items():
        assert isinstance(held[label], int | float) and held[label] == pytest.approx(value), label


def test_a_percent_is_a_fraction_formatted_as_a_percent_in_the_workbook() -> None:
    sheet = _book(_example("margin-by-grade"))["Report"]
    (row,) = [r for r in sheet.iter_rows() if r[0].value == "Margin rate"]
    assert round(row[1].value * 100, 1) == 30.6 and row[1].number_format == "0.0%"


def test_the_stated_parameters_are_listed_with_their_label_and_unit() -> None:
    sheet = _book(_example("two-currencies"))["Report"]
    rows = list(sheet.iter_rows(values_only=True))
    assert ("1 GBP = 1.17 EUR", 1.17, "EUR/GBP", "gbp_eur") in rows


def test_a_value_reads_with_its_separator_its_decimals_its_sign_and_its_unit() -> None:
    assert shown(Decimal("121450"), "number", 0, "EUR") == "121,450 EUR"
    assert shown(Decimal("149822.5"), "number", 2, "EUR") == "149,822.50 EUR"
    assert shown(Decimal("0.30581"), "percent", 1) == "30.6 %"
    assert shown(Decimal("-45"), "number", None, "kEUR") == "−45 kEUR"
    assert shown(Decimal("0.125"), "number", 2) == "0.13", "half up, not to even"
    assert shown(Decimal("-0.001"), "number", 2) == "0.00", "no minus sign on a zero"
    assert (shown(None), shown(True), shown("Open")) == ("—", "Yes", "Open")


# ── The deck: native charts, native tables, slides by section ─────────────────────────────────────────────


@pytest.mark.parametrize("name", EXAMPLES)
def test_every_chart_is_a_native_chart_holding_the_resolved_values(name: str) -> None:
    document = _example(name)
    deck = _deck(document)
    resolved = _resolved_charts(resolve_report(document).blocks)
    charts = _charts(deck)
    assert len(charts) == len(resolved) > 0 or not resolved
    for chart, expected in zip(charts, resolved, strict=True):
        assert re.fullmatch(r"/ppt/charts/chart\d+\.xml", str(chart.part.partname))
        assert chart.part.chart_workbook.xlsx_part is not None, "the data is editable in PowerPoint"
        plot = chart.plots[0]
        assert list(plot.categories) == [shown(c) for c in expected.categories]
        for series, values in zip(plot.series, expected.series, strict=True):
            assert series.name == values.label
            assert tuple(series.values) == tuple(float(v) for v in values.values if v is not None)


def test_the_tickets_are_counted_by_status_in_a_bar_and_by_person_in_a_doughnut() -> None:
    bar, doughnut = _charts(_deck(_example("tickets-by-status")))
    assert bar.chart_type == XL_CHART_TYPE.COLUMN_CLUSTERED
    assert dict(zip(bar.plots[0].categories, bar.plots[0].series[0].values, strict=True)) == TICKETS
    assert doughnut.chart_type == XL_CHART_TYPE.DOUGHNUT
    assert list(doughnut.plots[0].series[0].values) == [5.0, 4.0, 3.0], "value_desc: Ada, Bram, Chloe"


def test_the_trend_is_a_line_of_twelve_points_ending_at_the_last_value() -> None:
    (line,) = _charts(_deck(_example("monthly-trend")))
    assert line.chart_type == XL_CHART_TYPE.LINE_MARKERS
    values = line.plots[0].series[0].values
    assert len(values) == 12 and values[-1] == 137.0
    assert line.value_axis.axis_title.text_frame.text == "kEUR"


def _kinds_report() -> dict[str, Any]:
    document = _example("margin-by-grade")
    series = [{"label": "Margin", "value": {"aggregate": "sum", "column": "margin"}}]
    blocks: list[dict[str, Any]] = [
        {"type": "chart", "kind": kind, "dataset": "people", "x": "grade", "series": series}
        for kind in ("bar", "line", "area", "stacked", "doughnut")
    ]
    blocks.append({"type": "chart", "kind": "scatter", "dataset": "people", "x": "day_rate", "y": "margin"})
    document["blocks"] = blocks
    return document


def test_each_kind_of_chart_is_its_powerpoint_chart_and_a_scatter_holds_every_point() -> None:
    document = _kinds_report()
    charts = _charts(_deck(document))
    assert [c.chart_type for c in charts] == [
        XL_CHART_TYPE.COLUMN_CLUSTERED,
        XL_CHART_TYPE.LINE_MARKERS,
        XL_CHART_TYPE.AREA,
        XL_CHART_TYPE.COLUMN_STACKED,
        XL_CHART_TYPE.DOUGHNUT,
        XL_CHART_TYPE.XY_SCATTER,
    ]
    scatter = charts[-1]
    (expected,) = [b for b in resolve_report(document).blocks if isinstance(b, ResolvedChart) and b.points]
    across = [float(v.text) for v in scatter._chartSpace.xpath(".//c:ser/c:xVal//c:pt/c:v")]
    assert across == [float(x) for x, _ in expected.points]
    assert list(scatter.plots[0].series[0].values) == [float(y) for _, y in expected.points]


def test_a_charts_embedded_data_is_values_never_a_formula() -> None:
    charts = _charts(_deck(_kinds_report()))
    assert len(charts) == 6
    for chart in charts:
        book = load_workbook(io.BytesIO(chart.part.chart_workbook.xlsx_part.blob))
        for sheet in book.worksheets:
            assert all(cell.data_type != "f" for row in sheet.iter_rows() for cell in row)


def test_a_grouped_table_is_a_native_table_with_its_total_row() -> None:
    deck = _deck(_example("margin-by-grade"))
    tables = [shape.table for slide in deck.slides for shape in slide.shapes if shape.has_table]
    grouped = next(t for t in tables if len(t.columns) == 4)
    rows = [[cell.text for cell in row.cells] for row in grouped.rows]
    assert rows[0] == ["Grade", "Revenue (EUR)", "Margin (EUR)", "Margin rate"]
    assert rows[-1] == ["Total", "397,140", "121,450", "30.6 %"]
    assert grouped.cell(len(rows) - 1, 1).text_frame.paragraphs[0].runs[0].font.bold


def test_a_chart_that_shows_its_table_has_the_table_of_its_values() -> None:
    deck = _deck(_example("margin-by-grade"))
    tables = [shape.table for slide in deck.slides for shape in slide.shapes if shape.has_table]
    rows = [[cell.text for cell in row.cells] for row in tables[0].rows]
    assert rows == [
        ["Grade", "Margin (EUR)"],
        ["Junior", "26,250"],
        ["Confirmed", "38,430"],
        ["Senior", "45,570"],
        ["Manager", "11,200"],
    ]


def test_a_section_is_a_slide_titled_by_its_heading_and_continued_when_it_does_not_fit() -> None:
    deck = _deck(_example("two-scenarios"))
    titles = [s.shapes.title.text_frame.text for s in deck.slides]
    assert titles == ["Scenario A and scenario B", "By grade"]
    first = [shape for shape in deck.slides[0].shapes if shape.name.startswith("Figure")]
    assert len(first) == 4, "the three columns of figures sit on one slide"
    long = _example("tickets-by-status")
    long["datasets"][0]["rows"] = [[f"OPS-{i:03}", "A task", "Open", "Ada"] for i in range(60)]
    titles = [s.shapes.title.text_frame.text for s in _deck(long).slides]
    assert titles[0] == "OPS tickets" and titles[-1].startswith("OPS tickets (") and len(titles) >= 4
    keys = re.findall(r"OPS-\d{3}", _deck_text(_deck(long)))
    assert sorted(set(keys)) == [f"OPS-{i:03}" for i in range(60)], "no row is lost between two slides"


@pytest.mark.parametrize("name", EXAMPLES)
def test_every_shape_of_a_report_deck_is_on_its_slide(name: str) -> None:
    deck = _deck(_example(name))
    for slide in deck.slides:
        for shape in slide.shapes:
            assert shape.top >= 0 and shape.top + shape.height <= deck.slide_height, shape.name
            assert shape.left >= 0 and shape.left + shape.width <= deck.slide_width, shape.name


def test_a_deck_of_too_many_slides_is_refused_with_a_sentence() -> None:
    document = _example("tickets-by-status")
    document["blocks"] = [{"type": "heading", "level": 1, "text": f"Part {i}"} for i in range(70)]
    with pytest.raises(DocumentError, match="slides"):
        export_report(document, "pptx", accent=ACCENT)


def test_a_template_dresses_the_deck_and_the_document() -> None:
    plain_deck, plain_document = io.BytesIO(), io.BytesIO()
    Presentation().save(plain_deck)
    Document().save(plain_document)
    deck = _deck(_example("two-scenarios"), template=plain_deck.getvalue())
    assert deck.slide_width == Presentation().slide_width, "the template's 4:3, not the plain 16:9"
    assert deck.slides[0].shapes.title.text_frame.text == "Scenario A and scenario B"
    assert len(_charts(deck)) == 1
    data = export_report(
        _example("two-currencies"), "docx", accent=ACCENT, template=plain_document.getvalue()
    )
    assert "149,822.50 EUR" in _document_text(data)


# ── The document ──────────────────────────────────────────────────────────────────────────────────────────


def test_the_document_writes_headings_a_charts_values_tables_with_totals_and_a_callout() -> None:
    document = Document(io.BytesIO(export_report(_example("two-currencies"), "docx", accent=ACCENT)))
    assert ("Heading 1", "Margin over both countries, in EUR") in {
        (p.style.name, p.text) for p in document.paragraphs
    }
    cells = [[[c.text for c in row.cells] for row in table.rows] for table in document.tables]
    assert ["Total", "488,458.50", "149,822.50", "30.7 %"] in cells[-1]
    callout = next(t for t in cells if t[0][0].startswith("Conversion"))
    assert "converted once" in callout[0][0]
    tickets = Document(io.BytesIO(export_report(_example("tickets-by-status"), "docx", accent=ACCENT)))
    by_status = next(t for t in tickets.tables if t.rows[0].cells[0].text == "Status")
    assert {r.cells[0].text: r.cells[1].text for r in by_status.rows[1:]} == {
        k: str(v) for k, v in TICKETS.items()
    }


# ── The workbook ──────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", EXAMPLES)
def test_each_dataset_is_a_sheet_of_its_rows_numbers_typed_as_numbers(name: str) -> None:
    document = _example(name)
    resolved: ResolvedReport = resolve_report(document)
    book = _book(document)
    assert book.sheetnames[0] == "Report" and len(book.sheetnames) == 1 + len(resolved.datasets)
    for sheet, dataset in zip(book.worksheets[1:], resolved.datasets.values(), strict=True):
        assert sheet.max_row == len(dataset.rows) + 1
        for index, column in enumerate(dataset.columns, start=1):
            header = sheet.cell(row=1, column=index).value
            assert header == (f"{column.label} ({column.unit})" if column.unit else column.label)
            if column.type in ("number", "integer"):
                for row in range(2, sheet.max_row + 1):
                    cell = sheet.cell(row=row, column=index)
                    assert cell.data_type == "n" and isinstance(cell.value, int | float), (header, row)


@pytest.mark.parametrize("name", EXAMPLES)
def test_no_cell_of_the_workbook_holds_a_formula(name: str) -> None:
    data = export_report(_example(name), "xlsx", accent=ACCENT)
    book = load_workbook(io.BytesIO(data))
    for sheet in book.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                assert cell.data_type != "f", (sheet.title, cell.coordinate)
                assert not (isinstance(cell.value, str) and cell.value.startswith("=")), cell.coordinate
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        for part in package.namelist():
            if part.startswith("xl/worksheets/"):
                assert (
                    "<f>" not in package.read(part).decode("utf-8")
                    and "<f " not in package.read(part).decode()
                )


def test_a_text_that_looks_like_a_formula_stays_text() -> None:
    document = _example("tickets-by-status")
    document["datasets"][0]["rows"][0][1] = '=HYPERLINK("http://x.test","y")'
    data = export_report(document, "xlsx", accent=ACCENT)
    cell = load_workbook(io.BytesIO(data))["OPS work items"]["B2"]
    assert cell.data_type == "s" and cell.value.startswith("=HYPERLINK")
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        assert all("<f>" not in package.read(p).decode() for p in package.namelist() if p.endswith(".xml"))


def test_dates_are_dates_and_booleans_booleans() -> None:
    document = _example("monthly-trend")
    document["datasets"][0]["columns"].append({"name": "closed", "type": "boolean"})
    for index, row in enumerate(document["datasets"][0]["rows"]):
        row.append(index == 11)
    sheet = _book(document).worksheets[1]
    assert sheet["A2"].value == datetime.datetime(2026, 1, 1) and sheet["A2"].number_format == "yyyy-mm"
    assert sheet["C13"].value is True and sheet["C2"].value is False


# ── Refusals, and the child process ───────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("format_", ["pptx", "docx", "xlsx"])
def test_a_report_that_does_not_check_is_refused_with_its_sentence_and_no_file(format_: str) -> None:
    written: list[bytes] = []
    with pytest.raises(DocumentError) as refused:
        written.append(export_report(_refused(), format_, accent=ACCENT))
    assert written == []
    assert "`staff`" in str(refused.value) and str(refused.value).startswith("The report is refused.")


def test_a_format_a_report_is_not_exported_to_is_refused() -> None:
    with pytest.raises(DocumentError, match="pptx, docx or xlsx"):
        export_report(_example("margin-by-grade"), "md", accent=ACCENT)


async def test_the_child_process_gives_the_file_or_the_refusal() -> None:
    data = await export_report_in_child(_example("margin-by-grade"), "pptx", accent=ACCENT, timeout_s=60)
    assert "121,450 EUR" in _deck_text(Presentation(io.BytesIO(data)))
    with pytest.raises(DocumentError) as refused:
        await export_report_in_child(_refused(), "xlsx", accent=ACCENT, timeout_s=60)
    assert "`staff`" in str(refused.value) and "Traceback" not in str(refused.value)


async def test_the_rows_of_a_file_of_the_run_travel_to_the_child_read_by_the_caller() -> None:
    document = copy.deepcopy(_example("monthly-trend"))
    rows = document["datasets"][0].pop("rows")
    document["datasets"][0]["file"] = {"path": "outputs/monthly-margin.csv"}
    files = {"months": [[month, str(margin)] for month, margin in rows]}
    data = await export_report_in_child(document, "xlsx", accent=ACCENT, timeout_s=60, files=files)
    assert load_workbook(io.BytesIO(data)).worksheets[1].max_row == 13
    with pytest.raises(DocumentError, match="were not read"):
        await export_report_in_child(document, "xlsx", accent=ACCENT, timeout_s=60, files={})


def _heavy() -> dict[str, Any]:
    """S97-06's independent review: 32 computed columns of 500-character expressions over a union of eight
    copies, 23 KB that took 44 s to resolve. The exports resolve with the page's `resolve_report`."""
    expression = "+".join(["a*a"] * 124)
    return {
        "version": 1,
        "layout": "document",
        "title": "Heavy",
        "datasets": [
            {"name": "s", "columns": [{"name": "a", "type": "number"}], "rows": [[i] for i in range(900)]},
            {
                "name": "u",
                "columns": [{"name": "a", "type": "number"}],
                "union": ["s"] * 8,
                "computed": [{"name": f"c{j}", "expression": expression} for j in range(32)],
            },
        ],
        "blocks": [{"type": "table", "dataset": "u", "columns": ["a"]}],
    }


@pytest.mark.parametrize("format_", ["pptx", "docx", "xlsx"])
def test_a_report_that_would_compute_too_much_is_refused_before_it_is_computed_and_no_file_written(
    format_: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_core.report import resolve

    def never(*_: Any) -> Any:
        raise AssertionError("resolved")

    monkeypatch.setattr(resolve, "_resolve_dataset", never)
    with pytest.raises(DocumentError, match="would compute about 114,063,300 values, more than the 250,000"):
        export_report(_heavy(), format_, accent=ACCENT)


async def test_the_child_process_refuses_a_report_that_would_compute_too_much_at_once() -> None:
    import time

    started = time.perf_counter()
    with pytest.raises(DocumentError, match="would compute about"):
        await export_report_in_child(_heavy(), "xlsx", accent=ACCENT, timeout_s=60)
    assert time.perf_counter() - started < 20


def test_a_file_s_rows_are_weighed_once_read() -> None:
    """A dataset kept in a file of a run is weighed with the rows its caller read, before any is computed."""
    document = _heavy()
    del document["datasets"][0]["rows"]
    document["datasets"][0]["file"] = {"path": "outputs/s.csv"}
    with pytest.raises(DocumentError, match="would compute about 114,063,300 values"):
        export_report(document, "xlsx", accent=ACCENT, load_rows=lambda *_: [[str(i)] for i in range(900)])
