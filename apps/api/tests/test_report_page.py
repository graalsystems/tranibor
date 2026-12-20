# SPDX-License-Identifier: Apache-2.0
"""A report's page is the platform's, drawn from figures the platform computed (S97-06, ADR 0309 §2 and §3).

Through the real application: a person's `report` artifact and a run's are asked an address by a signed-in
browser, then opened on the content host by a browser without a cookie. What is checked here is what the
content host serves: the resolved figures as inert data, the renderer of `/libs/` and nothing else, under a
policy that runs that one script. What the browsers then do with it is
`apps/web/e2e-pages/report-page.spec.ts`.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
import tranibor_contracts as contracts
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_api.content import headers as policy
from tranibor_api.content import libraries
from tranibor_api.content.report import inert, page_data, read_report, renderer_of, shown
from tranibor_core.report import ReportRefusedError

from .kits.artifact_pages import (
    CLEAN,
    CONSOLE,
    CONTENT,
    ORIGIN,
    OWNER,
    Enter,
    a_runs_output,
    ask,
    ask_item,
    opened,
    pages_run,
    token_of,
)
from .kits.artifacts import _work_item
from .kits.person_artifacts import _write

pytestmark = pytest.mark.usefixtures("content_host")


@pytest.fixture(autouse=True)
def _no_page_kept() -> Any:
    """Each test makes its own pages: none is kept from another (`artifact_pages.report_page`)."""
    from tranibor_api.services import artifact_pages

    artifact_pages._MADE.clear()
    yield
    artifact_pages._MADE.clear()


RENDERER = renderer_of(libraries.load())
_DATA = re.compile(r'<script type="application/json" id="report-data">(.*?)</script>', re.DOTALL)


def _example(name: str) -> dict[str, Any]:
    path = contracts.schemas_dir() / "examples" / f"report.{name}.example.json"
    return dict(json.loads(path.read_text(encoding="utf-8")))


_written = iter(range(1_000))
CORPUS = ("margin-by-grade", "two-currencies", "tickets-by-status", "two-scenarios", "monthly-trend")


async def _a_report(store: FakeObjectStore, document: dict[str, Any], **what: Any) -> str:
    """A person's report, an artifact of its own each time: its head's id."""
    data = json.dumps(document).encode()
    what = {"type_": "report", "data": data, "layout": "page", "title": "Report", "provenance": CLEAN, **what}
    head, _ = await _write(store, OWNER, ORIGIN, f"figures-{next(_written)}", **what)
    return head


def _data_of(served: str) -> dict[str, Any]:
    """The data the page holds, as its renderer reads it."""
    found = _DATA.findall(served)
    assert len(found) == 1, "one element of data"
    held = found[0]
    assert not {"<", ">", "&"} & set(held), "no parser of HTML ends the element early"
    return dict(json.loads(held))


def _blocks(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Every block, those of columns included, in order."""
    out: list[dict[str, Any]] = []
    for block in data["blocks"]:
        out.append(block)
        for column in block.get("columns", []) if block["type"] == "columns" else []:
            out.extend(column)
    return out


def _figures(data: dict[str, Any]) -> dict[str, str]:
    return {
        item["label"]: item["text"] for b in _blocks(data) if b["type"] == "figures" for item in b["items"]
    }


async def _served(client: AsyncClient, owner: AsyncClient, head: str) -> tuple[str, dict[str, str]]:
    page = await opened(client, token_of(await ask(owner, head)))
    assert page.status_code == 200, page.text
    return page.text, dict(page.headers)


# ── The five corpus cases, figure by figure ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("example", "figures"),
    [
        ("margin-by-grade", {"Total margin": "121,450 EUR", "Margin rate": "30.6 %", "People": "10"}),
        ("two-currencies", {"Margin": "149,822.50 EUR", "Rate used": "1.17 EUR/GBP"}),
        ("tickets-by-status", {"Tickets": "12"}),
        ("two-scenarios", {"Scenario B": "131,640 EUR", "Difference": "+10,190 EUR", "Change": "+8.4 %"}),
        ("monthly-trend", {"Last month": "137 kEUR", "Change over the year": "−45 kEUR"}),
    ],
)
async def test_each_corpus_report_is_served_as_the_platforms_page_with_its_figures(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, example: str, figures: dict[str, str]
) -> None:
    owner = await people(OWNER)
    served, headers = await _served(client, owner, await _a_report(page_store, _example(example)))
    data = _data_of(served)
    assert data["format"] == 1 and data["title"] == _example(example)["title"]
    assert figures.items() <= _figures(data).items()
    # The platform's document: its data and its renderer, and not one script of the report's own.
    assert served.count("<script") == 2
    assert f'<script src="/libs/{RENDERER}"></script>' in served
    csp = headers["content-security-policy"]
    assert csp == policy.report_headers(f"https://{CONTENT}", CONSOLE, RENDERER)["Content-Security-Policy"]
    assert f"script-src https://{CONTENT}/libs/{RENDERER};" in csp and "'unsafe-inline' https" not in csp


async def test_the_figures_of_the_charts_and_tables_are_the_resolved_ones(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    owner = await people(OWNER)
    tickets = _data_of(
        (await _served(client, owner, await _a_report(page_store, _example("tickets-by-status"))))[0]
    )
    by_status, by_person = [b for b in _blocks(tickets) if b["type"] == "chart"]
    shown_ = dict(
        zip(by_status["categories"], [v["text"] for v in by_status["series"][0]["values"]], strict=True)
    )
    assert shown_ == {"Open": "3", "In progress": "3", "Waiting": "2", "Done": "4"}
    assert by_person["kind"] == "doughnut" and by_person["categories"] == ["Ada", "Bram", "Chloe"]
    assert [v["value"] for v in by_person["series"][0]["values"]] == ["5", "4", "3"]
    (table,) = [b for b in _blocks(tickets) if b["type"] == "table"]
    assert len(table["rows"]) == 12 and table["rows"][0][0] == {"text": "OPS-101"} and table["totals"] is None

    margins = _data_of(
        (await _served(client, owner, await _a_report(page_store, _example("margin-by-grade"))))[0]
    )
    (chart,) = [b for b in _blocks(margins) if b["type"] == "chart"]
    assert [v["value"] for v in chart["series"][0]["values"]] == ["26250", "38430", "45570", "11200"]
    (grades,) = [b for b in _blocks(margins) if b["type"] == "table"]
    # The total row is computed over all the rows, its first cell the platform's word.
    assert [c["text"] for c in grades["totals"]] == ["Total", "397,140", "121,450", "30.6 %"]
    assert grades["columns"][1] == {"label": "Revenue", "unit": "EUR", "numeric": True}

    trend = _data_of(
        (await _served(client, owner, await _a_report(page_store, _example("monthly-trend"))))[0]
    )
    (line,) = [b for b in _blocks(trend) if b["type"] == "chart"]
    assert line["kind"] == "line" and len(line["categories"]) == 12 and line["show_table"] is True
    assert line["series"][0]["values"][-1] == {"text": "137 kEUR", "value": "137"}


def test_a_value_is_written_once_and_exactly() -> None:
    from decimal import Decimal

    assert shown(Decimal("149822.499"), decimals=2, unit="EUR") == "149,822.50 EUR"  # half up, never a float
    assert shown(Decimal("-45"), unit="kEUR", signed=True) == "−45 kEUR"
    assert shown(Decimal("0"), signed=True) == "0"
    assert shown(None) == "—" and shown(True) == "Yes"
    data = page_data(read_report(json.dumps(_example("margin-by-grade")).encode()))
    (rate,) = [
        i for b in _blocks(data) if b["type"] == "figures" for i in b["items"] if i["label"] == "Margin rate"
    ]
    assert rate["value"].startswith("0.30581155"), "the exact decimal, for the geometry and the order"


# ── A report that cannot be drawn is not served, and the refusal says why ─────────────────────────────────


async def test_a_report_that_fails_its_check_gets_no_address_and_the_refusal_says_why(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    owner = await people(OWNER)
    wrong = _example("margin-by-grade")
    wrong["blocks"][2]["dataset"] = "sales"
    refused = await ask(owner, await _a_report(page_store, wrong))
    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_report")
    assert "sales" in refused.json()["detail"], refused.json()
    for broken in (b"{not json", b"[1, 2]"):
        head, _ = await _write(
            page_store, OWNER, ORIGIN, "broken", type_="report", data=broken, layout="page", provenance=CLEAN
        )
        assert (await ask(owner, head)).json()["code"] == "invalid_report"


def test_a_report_whose_rows_are_in_a_file_is_refused_with_the_sentence_that_says_so() -> None:
    document = _example("margin-by-grade")
    document["datasets"][0].pop("rows")
    document["datasets"][0]["file"] = {"path": "margins.csv"}
    with pytest.raises(ReportRefusedError, match="in a file, and none was read"):
        read_report(json.dumps(document).encode())


def _amplifier(rows: int, blocks: int) -> dict[str, Any]:
    """A few kilobytes that multiply: eight datasets united, the union tabled by many blocks of 64 columns."""
    sources = [
        {"name": f"s{i}", "columns": [{"name": "a", "type": "number"}], "rows": [[1]] * rows}
        for i in range(8)
    ]
    union = {"name": "u", "columns": [{"name": "a", "type": "number"}], "union": [f"s{i}" for i in range(8)]}
    table = {"type": "table", "dataset": "u", "columns": ["a"] * 64}
    return {
        "version": 1,
        "layout": "document",
        "title": "Small",
        "datasets": [*sources, union],
        "blocks": [table] * blocks,
    }


async def test_a_report_that_would_compute_more_than_a_page_draws_is_refused_before_it_is_computed(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The schema bounds each part, not what they multiply to: 500 rows by 8, tabled four times in 64
    columns, are 18 kB that resolved to 30 MB in 43 s before the bound. Refused without resolving, by
    `tranibor_core.report` (so the exports are bounded alike)."""
    from tranibor_api.content import report
    from tranibor_core.report import resolve

    small = _amplifier(500, 4)
    assert len(json.dumps(small)) < 40_000
    assert report.weight(report.check_report(small)) > report.MAX_VALUES

    def never(*_: Any) -> Any:
        raise AssertionError("resolved")

    monkeypatch.setattr(resolve, "_resolve_dataset", never)
    with pytest.raises(ReportRefusedError, match="would compute about 1,032,000 values"):
        read_report(json.dumps(small).encode())
    owner = await people(OWNER)
    refused = await ask(owner, await _a_report(page_store, small))
    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_report")
    assert "more than the 250,000 a report may" in refused.json()["detail"]


def test_a_report_of_the_largest_dataset_tabled_and_charted_is_under_the_bound() -> None:
    """5,000 rows (the schema's most) of ten columns, tabled whole and charted twice, still draws; the five
    reports of the corpus weigh a few hundred values."""
    from tranibor_api.content import report

    columns = [{"name": f"c{i}", "type": "number"} for i in range(9)] + [{"name": "k", "type": "text"}]
    document = {
        "version": 1,
        "layout": "document",
        "title": "Large",
        "datasets": [
            {
                "name": "d",
                "columns": columns,
                "rows": [[n + i for i in range(9)] + [f"group {n % 40}"] for n in range(5000)],
            }
        ],
        "blocks": [
            {"type": "table", "dataset": "d", "columns": [c["name"] for c in columns]},
            {
                "type": "chart",
                "kind": "bar",
                "dataset": "d",
                "x": "k",
                "series": [{"label": "Sum", "value": {"aggregate": "sum", "column": "c1"}}],
            },
            {"type": "chart", "kind": "scatter", "dataset": "d", "x": "c1", "y": "c2"},
        ],
    }
    assert report.weight(report.check_report(document)) <= report.MAX_VALUES
    assert len(page_data(read_report(json.dumps(document).encode()))["blocks"][0]["rows"]) == 5000
    for name in CORPUS:
        assert report.weight(report.check_report(_example(name))) < 2_000, name


def _one_cell(cell: str) -> bytes:
    """A report of one table whose first number is `cell`, written as JSON text."""
    columns = '[{"name":"k","type":"text"},{"name":"a","type":"number"}]'
    return (
        '{"version":1,"layout":"document","title":"t","datasets":[{"name":"d","columns":' + columns + ","
        '"rows":[["x",' + cell + '],["y",2]]}],"blocks":[{"type":"table","dataset":"d","columns":["k","a"]}]}'
    ).encode()


@pytest.mark.parametrize(
    ("cell", "said"),
    [
        ("NaN", "not JSON"),
        ("-Infinity", "not JSON"),
        ("1e400", "at most 24 digits"),
        ("1" * 39, "at most 24 digits"),
        ("-1e24", "at most 24 digits"),
    ],
)
async def test_a_value_no_page_writes_is_refused_and_not_a_crash(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, cell: str, said: str
) -> None:
    """Python's reader takes `NaN`, reads `1e400` as infinite, and a computed product can have thousands of
    digits: each is the report's refusal, at the address as at the page, never an error of the server."""
    owner = await people(OWNER)
    with pytest.raises(ReportRefusedError, match=said):
        page_data(read_report(_one_cell(cell)))
    head, _ = await _write(
        page_store,
        OWNER,
        ORIGIN,
        f"cell-{next(_written)}",
        type_="report",
        data=_one_cell(cell),
        layout="page",
        provenance=CLEAN,
    )
    refused = await ask(owner, head)
    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_report")
    assert said in refused.json()["detail"]


def test_a_tiny_value_is_written_as_its_exponent() -> None:
    from decimal import Decimal

    from tranibor_api.content.report import exact

    assert exact(Decimal("1E-300")) == "1E-300"
    assert exact(Decimal("0.000125")) == "0.000125" and exact(Decimal("121450.00")) == "121450.00"
    assert shown(Decimal("1E-300")) == "0.00"


async def test_an_address_whose_report_no_longer_resolves_opens_the_refusal(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked again at each opening: a report the renderer of the day cannot resolve is not served."""
    from tranibor_api.services import artifact_pages

    owner = await people(OWNER)
    token = token_of(await ask(owner, await _a_report(page_store, _example("two-currencies"))))

    def refuses(data: bytes) -> Any:
        raise ReportRefusedError(["No longer."])

    monkeypatch.setattr(artifact_pages, "read_report", refuses)
    # The page made when the address was asked is no longer kept (another replica, a restart).
    artifact_pages._MADE.clear()
    answer = await opened(client, token)
    assert (answer.status_code, answer.content) == (404, policy.REFUSAL)


# ── What decides that a report opens (ADR 0309 §3) ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "provenance",
    [
        {**CLEAN, "tainted": True},
        {
            **CLEAN,
            "sources": [{"kind": "file", "ref": {"file": "f1"}, "label": "q4.csv", "restricted": False}],
        },
        {**CLEAN, "sources": [{"kind": "knowledge", "ref": {"id": "k"}, "label": "HR", "restricted": True}]},
        None,
    ],
)
async def test_a_report_opens_whatever_it_was_made_from_for_whoever_reads_it(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, provenance: dict[str, Any] | None
) -> None:
    """Nothing of the model runs in its page: the setting, the taint and the sources decide nothing."""
    owner = await people(OWNER)
    head = await _a_report(page_store, _example("monthly-trend"), provenance=provenance)
    for setting in ("off", "not_sourced"):
        await pages_run(setting)
        assert (await opened(client, token_of(await ask(owner, head)))).status_code == 200, setting


async def test_a_runs_report_opens_without_the_setting_that_a_runs_page_needs(
    client: AsyncClient, admin: str, project: dict[str, Any], page_store: FakeObjectStore
) -> None:
    item = await _work_item(client, project)
    await a_runs_output(
        page_store,
        project,
        item,
        name="margins",
        type_="report",
        data=json.dumps(_example("two-scenarios")).encode(),
    )
    await pages_run("not_sourced")
    asked = await ask_item(client, item["id"], "margins")
    # Made from a source like a run's page, it is not shown inert (ADR 0338 §5): its renderer runs.
    assert asked.json()["inert"] is False
    token = token_of(asked)
    page = await opened(client, token)
    assert page.status_code == 200 and "+10,190 EUR" in json.dumps(_data_of(page.text), ensure_ascii=False)
    origin = f"https://{CONTENT}"
    assert (
        page.headers["content-security-policy"]
        == (policy.report_headers(origin, CONSOLE, RENDERER)["Content-Security-Policy"])
    )
    assert 'sandbox="allow-scripts"' in (await opened(client, token, "s")).text


async def test_a_report_needs_a_content_origin(
    people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    owner = await people(OWNER)
    head = await _a_report(page_store, _example("monthly-trend"))
    monkeypatch.delenv("TRANIBOR_CONTENT_ORIGIN")
    reset_settings_cache()
    assert (await ask(owner, head)).json()["code"] == "no_content_origin"


# ── Every text of a report is data, never markup ───────────────────────────────────────────────────────────

HOSTILE_LABEL = "</script><img src=x onerror=alert(1)>"
HOSTILE_CELL = "<b>bold</b><script>alert(2)</script>"
HOSTILE_TITLE = "javascript:alert(3)</title><script>alert(4)</script>"


def hostile_report() -> dict[str, Any]:
    """A report whose every text a person could see is an attack: what the renderer must write as text."""
    document = _example("tickets-by-status")
    document["title"] = HOSTILE_TITLE
    document["datasets"][0]["rows"][0][1] = HOSTILE_CELL
    document["datasets"][0]["rows"][0][3] = HOSTILE_LABEL
    document["blocks"][0]["text"] = HOSTILE_TITLE
    document["blocks"][1]["items"][0]["label"] = HOSTILE_LABEL
    document["blocks"].append({"type": "text", "markdown": f"[click](javascript:alert(5)) {HOSTILE_CELL}"})
    return document


async def test_a_hostile_text_stays_data_in_the_page(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    owner = await people(OWNER)
    served, _ = await _served(client, owner, await _a_report(page_store, hostile_report()))
    assert served.count("<script") == 2 and "<img" not in served and "<b>" not in served
    assert f"<title>{HOSTILE_TITLE.replace('<', '&lt;').replace('>', '&gt;')}</title>" in served
    data = _data_of(served)
    said = json.dumps(data, ensure_ascii=False)
    for hostile in (HOSTILE_LABEL, HOSTILE_CELL, HOSTILE_TITLE):
        assert json.dumps(hostile)[1:-1] in said, hostile
    (table,) = [b for b in _blocks(data) if b["type"] == "table"]
    assert table["rows"][0][1]["text"] == HOSTILE_CELL


def test_inert_json_has_no_character_that_ends_its_element() -> None:
    held = inert({"a": "</script><!--<script>&amp; "})
    assert not {"<", ">", "&"} & set(held)
    assert json.loads(held) == {"a": "</script><!--<script>&amp; "}


# ── What a page costs (S97-06's independent review, 2026-12-18) ─────────────────────────────────────────────


async def test_a_title_of_marks_is_written_once_and_the_data_once(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    """The page was made by replacing marks, the title first: a title of `@DATA@` thirty-three times
    copied the data into the page thirty-four times (102 KB to 3.46 MB). It is written in one pass now."""
    document = {
        "version": 1,
        "layout": "document",
        "title": "@DATA@" * 33,
        "datasets": [{"name": "d", "columns": [{"name": "t", "type": "text"}], "rows": [["y" * 1000]] * 100}],
        "blocks": [{"type": "table", "dataset": "d", "columns": ["t"]}],
    }
    owner = await people(OWNER)
    served, _ = await _served(client, owner, await _a_report(page_store, document))
    plain, _ = await _served(client, owner, await _a_report(page_store, {**document, "title": "t"}))
    assert f"<title>{'@DATA@' * 33}</title>" in served
    assert served.count("y" * 1000) == plain.count("y" * 1000) == 100
    # The title twice (the page's and the data's), nothing more.
    assert len(served) - len(plain) == 2 * (len("@DATA@" * 33) - 1)
    assert _data_of(served)["title"] == "@DATA@" * 33


def test_a_page_over_its_bound_in_mib_is_refused_before_it_is_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.content import report

    document = {
        "version": 1,
        "layout": "document",
        "title": "Texts",
        "datasets": [
            {"name": "d", "columns": [{"name": "t", "type": "text"}], "rows": [["<&>" * 300]] * 100}
        ],
        "blocks": [{"type": "table", "dataset": "d", "columns": ["t"]}],
    }
    resolved = read_report(json.dumps(document).encode())
    page = report.report_document(resolved, RENDERER)
    data = page_data(resolved)
    # Counted as the page is written: each text as escaped JSON, `<`, `>` and `&` as six bytes each, and
    # a byte or two of separators an item, never fewer.
    assert len(inert(data)) <= report.page_bytes(data) <= len(inert(data)) * 1.01
    monkeypatch.setattr(report, "MAX_PAGE_BYTES", len(page) - 1)

    def never(_: Any) -> str:
        raise AssertionError("written")

    monkeypatch.setattr(report, "inert", never)
    with pytest.raises(ReportRefusedError, match=r"would be 0\.5 MiB, more than the 0 MiB a page is"):
        report.report_document(resolved, RENDERER)


async def test_a_report_s_page_is_made_once_in_its_own_threads_and_only_when_the_page_is_asked(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asking the address makes the page and keeps it; the shell (`/s/`) makes nothing; the page opened is
    the one kept. Each is made in the reports' own threads, never the default executor's."""
    import threading

    from tranibor_api.services import artifact_pages

    made: list[str] = []
    make = artifact_pages._report_page

    def counted(data: bytes, renderer: str) -> bytes:
        made.append(threading.current_thread().name)
        return make(data, renderer)

    monkeypatch.setattr(artifact_pages, "_report_page", counted)
    owner = await people(OWNER)
    token = token_of(await ask(owner, await _a_report(page_store, _example("monthly-trend"))))
    assert len(made) == 1 and made[0].startswith("tranibor-report")
    assert (await opened(client, token)).status_code == 200
    assert len(made) == 1, "the page asked is the one made for the address"
    artifact_pages._MADE.clear()
    assert (await opened(client, token, part="s")).status_code == 200
    assert len(made) == 1, "the shell makes no page"
    assert (await opened(client, token)).status_code == 200
    assert len(made) == 2


async def test_a_refusal_is_kept_too_and_says_the_same() -> None:
    from tranibor_api.services import artifact_pages

    broken = b'{"version": 1}'
    for _ in range(2):
        with pytest.raises(ReportRefusedError, match="At `layout`"):
            await artifact_pages.report_page("digest-of-broken", broken, RENDERER)
    assert isinstance(artifact_pages._MADE[("digest-of-broken", RENDERER)], tuple)


@pytest.mark.parametrize(
    ("raw", "said"),
    [
        (
            b'{"version":1,"layout":"document","title":"t","datasets":[{"name":"d","columns":[{"name":"a",'
            b'"type":"integer"}],"rows":[[1e400]]}],"blocks":[{"type":"table","dataset":"d","columns":["a"]}]}',
            "at most 24 digits",
        ),
        (
            b'{"version":1,"layout":"document","title":"t","datasets":[{"name":"d","columns":[{"name":"a",'
            b'"type":"number"}],"rows":[[1e400],[-1e400]]}],"blocks":[{"type":"figures","dataset":"d","items":'
            b'[{"label":"s","value":{"aggregate":"sum","column":"a"}}]}]}',
            "at most 24 digits",
        ),
        (
            b'{"version":1,"layout":"document","title":"t","parameters":[{"name":"p","value":1e400,"label":"P"}],'
            b'"datasets":[],"blocks":[{"type":"divider"}]}',
            "The parameter `p` is not a number",
        ),
        (b"[" * 10_000 + b"]" * 10_000, "nests deeper"),
        (
            b'{"version":1,"blocks":[{"type":"text","markdown":' + b"[" * 50_000 + b"]" * 50_000 + b"}]}",
            "nests",
        ),
    ],
)
async def test_a_hostile_number_or_nesting_is_a_422_and_never_a_500(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, raw: bytes, said: str
) -> None:
    owner = await people(OWNER)
    head, _ = await _write(
        page_store,
        OWNER,
        ORIGIN,
        f"hostile-{next(_written)}",
        type_="report",
        data=raw,
        layout="page",
        provenance=CLEAN,
    )
    refused = await ask(owner, head)
    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_report"), refused.text
    assert said in refused.json()["detail"]
