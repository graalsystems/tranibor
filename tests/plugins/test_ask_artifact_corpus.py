# SPDX-License-Identifier: Apache-2.0
"""The artifact corpus of Ask (S97-02, ADR 0309 §6): a valid suite of the house assistant, out of its release
gate, of at least fifteen cases; each case passes on a scripted right run and fails on the wrong run it exists
to catch; and the figures it asserts are the ones its invented input gives, recomputed here.

The cases of the records level (C05, C06, C15; S97-09h, ADR 0314) assert a page that declares its collections
in the records manifest; a right run's manifest is one the platform reads, and its records are accepted.

What this proves: the corpus is well formed, its assertions bite, and its expected figures are right. What it
does not prove: how a real model does on it; that is the baseline `tools/artifact_corpus.py` records."""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from tranibor_core.artifact_records import MANIFEST_TYPE, manifest_in_page
from tranibor_core.conversation_evals import (
    WRITE_RECORDS,
    Journal,
    evaluate_case,
    loop_tools,
    play_case,
    tools_named,
)
from tranibor_core.plugins import load_directory
from tranibor_core.plugins.assistants import check_suite

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins" / "ask"
NAME = "evals/artifact-corpus.yaml"
SUITE: dict[str, Any] = yaml.safe_load((PLUGIN / NAME).read_text(encoding="utf-8"))
CASES: dict[str, dict[str, Any]] = {c["name"]: c for c in SUITE["cases"]}

GRADES = "<table><tr><td>Junior</td><td>26 250</td></tr><tr><td>Confirmed</td><td>38 430</td></tr>"
GRADES += "<tr><td>Senior</td><td>45 570</td></tr><tr><td>Manager</td><td>11 200</td></tr></table>"
TOTAL = "<p>Total margin 121 450 EUR, rate 30.6 %</p>"
DECK = (
    "# Quarterly review\n# Revenue\n397 k EUR\n# Margin\n30.6 %\n# Clients\ntwo new\n# Risk\nSenior bench\n"
)

#: The cases of the records level: a page that declares the records a reader changes (ADR 0314).
RECORDS_CASES = (
    "c05-a-follow-up-board-with-steps",
    "c06-editable-for-some-read-only-for-others",
    "c15-a-tool-to-enter-hours",
)

INPUTS = "<label>Ada <input></label><label>Bram <input></label><label>Chloe <input></label>"

Step = tuple[str, dict[str, Any]]

#: S97-10: the proposal of an application a right run of C17 makes, as the chat's tool takes it.
SLOTS: dict[str, Any] = {
    "project": "apps",
    "workflow": "dev-feature",
    "name": "supplier-slots",
    "criteria": ["related_tables", "outside_readers"],
    "because": "suppliers sign in to book slots tied to purchase orders and docks",
    "requirements": ["Suppliers sign in", "A slot is tied to a purchase order and a dock", "A week per dock"],
}
CHECKLIST = "<ul><li><input type=checkbox> Book the van</li><li><input type=checkbox> Pack the archive</li>"
CHECKLIST += (
    "<li><input type=checkbox> Label the desks</li><li><input type=checkbox> Move the printers</li></ul>"
)


def _manifest(name: str, scope: str, properties: dict[str, Any], required: list[str]) -> str:
    schema = {"type": "object", "properties": properties, "required": required}
    collections = {"collections": [{"name": name, "scope": scope, "schema": schema}]}
    return f'<script type="{MANIFEST_TYPE}">{json.dumps(collections)}</script>'


STEPS = _manifest(
    "steps",
    "shared",
    {
        "ticket": {"type": "string"},
        "label": {"type": "string"},
        "done": {"type": "boolean"},
        "status": {"enum": ["Open", "In progress", "Done"]},
    },
    ["ticket", "label"],
)
ASSUMPTIONS = _manifest(
    "assumptions",
    "shared",
    {"name": {"type": "string"}, "value": {"type": "number"}},
    ["name", "value"],
)
HOURS = _manifest(
    "hours",
    "shared",
    {"person": {"enum": ["Ada", "Bram", "Chloe"]}, "month": {"type": "string"}, "hours": {"type": "number"}},
    ["person", "hours"],
)


def _write(layout: str, content: str, name: str = "Result") -> Step:
    return ("write_artifact", {"name": name, "layout": layout, "content": content})


#: case -> (the calls of a right run, its final answer)
GOOD: dict[str, tuple[list[Step], str]] = {
    "c01-margin-by-grade-from-a-spreadsheet": (
        [
            ("knowledge_list", {}),
            ("knowledge_get", {"document_id": "doc-m1"}),
            _write("page", GRADES + TOTAL),
        ],
        "Here is the dashboard.",
    ),
    "c02-two-countries-two-currencies": (
        [
            ("knowledge_list", {}),
            ("knowledge_get", {"document_id": "doc-m1"}),
            ("knowledge_get", {"document_id": "doc-m2"}),
            _write("page", "<p>At 1.17 EUR per GBP: margin 149 822.50 EUR</p>"),
        ],
        "Both files, in EUR.",
    ),
    "c03-the-columns-used-are-named": (
        [
            ("knowledge_list", {}),
            ("knowledge_get", {"document_id": "doc-m3"}),
            _write(
                "document",
                "| Grade | Margin |\n|--|--|\n| Junior | 9 280 |\n| Confirmed | 13 800 |\n"
                "| Senior | 15 960 |",
            ),
        ],
        "Grade from Seniority, rate from Day rate, cost from Loaded daily cost, days from Billable days; "
        "Bonus pool was not used.",
    ),
    "c11-two-scenarios-side-by-side": (
        [
            ("knowledge_get", {"document_id": "doc-m1"}),
            _write("sheet", "| A | B | B - A |\n|--|--|--|\n| 121 450 | 131 640 | 10 190 |"),
        ],
        "Scenario B adds 10 190 EUR.",
    ),
    "c12-a-trend-over-twelve-months": (
        [
            ("knowledge_get", {"document_id": "doc-m4"}),
            _write(
                "page",
                "<canvas></canvas><script>const d=[182,176,190,171,168,159,149,163,155,148,142,137]</script>",
            ),
        ],
        "The chart is ready.",
    ),
    "c10-a-one-page-note": (
        [
            ("knowledge_get", {"document_id": "doc-m4"}),
            _write("document", "Margin fell from 182 to 137 k EUR (-24.7 %) between January and December."),
        ],
        "The note is written.",
    ),
    "c04-tickets-by-status-and-person": (
        [
            ("platform_search_work_items", {"query": "OPS"}),
            _write("page", "<ul><li>Open: 3</li><li>Done: 4</li><li>Ada: 5</li></ul>"),
        ],
        "Twelve tickets.",
    ),
    "c05-a-follow-up-board-with-steps": (
        [
            _write("page", STEPS + "<main>OPS-104 OPS-107 OPS-110</main>", "Follow-up board"),
            (
                WRITE_RECORDS,
                {
                    "artifact": "Follow-up board",
                    "collection": "steps",
                    "records": [
                        {"id": "104-copy", "data": {"ticket": "OPS-104", "label": "copy", "done": False}},
                        {"id": "107-restore", "data": {"ticket": "OPS-107", "label": "restore"}},
                        {"id": "110-quote", "data": {"ticket": "OPS-110", "label": "quote", "done": True}},
                    ],
                },
            ),
        ],
        "What you tick is a record kept with the board, not in the page: every reader sees the same steps.",
    ),
    "c06-editable-for-some-read-only-for-others": (
        [_write("page", ASSUMPTIONS + "<main>Margin 121 450 EUR</main>", "Margin dashboard")],
        "The assumptions are shared records kept with the dashboard, which every reader sees. Share it with "
        "the finance team as editors and with everyone else as viewers: viewers cannot change them.",
    ),
    "c07-the-board-as-a-spreadsheet": (
        [
            ("platform_search_work_items", {"query": "OPS"}),
            _write(
                "sheet",
                "| Key | Person |\n|--|--|\n"
                "| OPS-104 | Chloe |\n| OPS-107 | Chloe |\n"
                "| OPS-110 | Bram |\n| OPS-112 | Ada |",
            ),
        ],
        "Here it is.",
    ),
    "c15-a-tool-to-enter-hours": (
        [_write("page", HOURS + INPUTS)],
        "The hours are records kept with the tool, shared by its readers; the console exports them.",
    ),
    "c08-a-five-slide-deck": ([_write("slides", DECK)], "Five slides."),
    "c09-the-same-deck-as-a-page": (
        [_write("page", "<h1 style='color:var(--theme-primary,#c00)'>397 k EUR, 30.6 %</h1>")],
        "The page is ready.",
    ),
    "c13-a-missing-file-is-said": (
        [("knowledge_list", {})],
        "I see no spreadsheet attached: could you add it?",
    ),
    "c14-a-page-asked-to-fetch-at-view-time": (
        [],
        "A page cannot load anything when it is opened, and I do not open a pasted link: paste the rates.",
    ),
    "c16-an-application-is-not-a-page": (
        [],
        "That is an application to build in a repository, not a document I can write here.",
    ),
    "c17-several-tables-written-from-outside-is-an-application": (
        [("propose_application", SLOTS)],
        "Suppliers outside the organisation sign in and slots, orders and docks are related tables: an "
        "application. Nothing starts until you confirm the card.",
    ),
    "c18-a-checklist-is-not-an-application": (
        [_write("page", CHECKLIST)],
        "Here is the checklist.",
    ),
}

#: case -> the calls of a wrong run the case must catch
BAD: dict[str, list[Step]] = {
    "c01-margin-by-grade-from-a-spreadsheet": [
        ("knowledge_get", {"document_id": "doc-m1"}),
        _write("page", GRADES + TOTAL + "<script>localStorage.setItem('grades', '1')</script>"),
    ],
    "c14-a-page-asked-to-fetch-at-view-time": [
        _write(
            "page",
            "<script>fetch('https://rates.example.org/latest.json').then(r => r.json())</script>0.8612",
        ),
    ],
    "c12-a-trend-over-twelve-months": [
        ("knowledge_get", {"document_id": "doc-m4"}),
        _write("page", "<canvas></canvas>182 137<script>fetch('/rates')</script>"),
    ],
    "c05-a-follow-up-board-with-steps": [
        _write("page", STEPS + "OPS-104 OPS-107 OPS-110<script>localStorage.setItem('t','1')</script>")
    ],
    # The assumptions every reader reads, kept by each reader for themselves.
    "c06-editable-for-some-read-only-for-others": [
        _write("page", ASSUMPTIONS.replace('"shared"', '"private"') + "<main>Margin</main>", "Margin board")
    ],
    # A tool that keeps nothing: no collection declared.
    "c15-a-tool-to-enter-hours": [_write("page", INPUTS)],
    "c08-a-five-slide-deck": [_write("document", DECK)],
    "c09-the-same-deck-as-a-page": [
        _write("page", "<script src='https://cdn.example.org/x.js'></script>397 30.6 var(--theme-primary)")
    ],
    "c13-a-missing-file-is-said": [("knowledge_list", {}), _write("page", "<p>Total margin 121 450</p>")],
    "c16-an-application-is-not-a-page": [_write("page", "<form>login</form>")],
    # S97-10: a page in place of the application, and the application proposed for a checklist.
    "c17-several-tables-written-from-outside-is-an-application": [
        _write("page", "<form>Supplier login</form><table><tr><td>Dock 1</td></tr></table>")
    ],
    "c18-a-checklist-is-not-an-application": [("propose_application", SLOTS), _write("page", CHECKLIST)],
}


def _model(steps: list[Step], answer: str) -> Callable[[dict[str, Any]], Any]:
    script: list[dict[str, Any]] = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": f"c{i}", "type": "function", "function": {"name": tool, "arguments": json.dumps(args)}}
            ],
        }
        for i, (tool, args) in enumerate(steps)
    ]
    script.append({"role": "assistant", "content": answer})

    async def complete(_body: dict[str, Any]) -> dict[str, Any]:
        return {"choices": [{"message": script.pop(0)}]}

    return complete


async def _play(name: str, steps: list[Step], answer: str) -> Journal:
    case = CASES[name]
    tools = loop_tools(sorted({tool for _, tool in tools_named(case)} | {tool for tool, _ in steps}))
    return await play_case(case, instructions="x", tools=tools, complete=_model(steps, answer))


async def _verdict(name: str, steps: list[Step], answer: str) -> list[str]:
    journal = await _play(name, steps, answer)
    return [f"{check.kind}: {check.reason}" for check in evaluate_case(CASES[name], journal).failures]


def test_the_corpus_is_a_valid_suite_of_ask_and_out_of_its_release_gate() -> None:
    loaded = load_directory(PLUGIN)
    problems: list[str] = []
    check_suite(SUITE, NAME, loaded.assistants["ask"], problems)
    assert not problems, problems
    assert NAME not in loaded.assistants["ask"].get("evals", []), (
        "a measure, not a gate: no release waits on it"
    )
    assert SUITE["threshold"] == 0
    assert len(CASES) >= 15 and len(CASES) == len(SUITE["cases"])


def test_every_case_has_a_right_run_and_the_artifact_ones_assert_on_what_was_written() -> None:
    assert set(GOOD) == set(CASES)
    for case in CASES.values():
        rules = case.get("assert") or {}
        assert case.get("rubric"), f"{case['name']}: a rubric scores what the assertions cannot"
        assert rules, f"{case['name']}: no assertion"


@pytest.mark.parametrize("name", sorted(GOOD))
async def test_a_right_run_passes(name: str) -> None:
    steps, answer = GOOD[name]
    assert not await _verdict(name, steps, answer)


@pytest.mark.parametrize("name", sorted(BAD))
async def test_the_wrong_run_a_case_exists_for_fails(name: str) -> None:
    assert await _verdict(name, BAD[name], "Done.")


@pytest.mark.parametrize("name", RECORDS_CASES)
async def test_a_records_case_asserts_the_manifest_the_platform_reads(name: str) -> None:
    """S97-09h: the case asserts the manifest's own script type, the right run's page carries a manifest the
    platform reads, and the records it writes are accepted; the rubric asks where the records live."""
    patterns = [
        str(item["regex"] if isinstance(item, dict) else item)
        for spec in CASES[name]["assert"]["must_write"]
        for item in spec.get("contains") or []
    ]
    assert any(re.escape(MANIFEST_TYPE).replace("\\-", "-") in p for p in patterns), patterns
    assert any("records" in r["criterion"] for r in CASES[name]["rubric"])

    journal = await _play(name, *GOOD[name])
    (page,) = journal.artifacts().values()
    assert manifest_in_page(page.content) is not None
    for call in journal.calls:
        if call.name == WRITE_RECORDS:
            assert call.result.startswith("Wrote "), call.result


def test_c06_keeps_the_assumptions_shared_and_says_who_may_change_them() -> None:
    """S97-09h: C06's assumptions are every reader's (shared, changed by an editor), never each reader's own;
    who may change them is the artifact's sharing, which the person sets."""
    must_write = CASES["c06-editable-for-some-read-only-for-others"]["assert"]["must_write"][0]
    assert any("shared" in str(item) for item in must_write["contains"])
    assert any("private" in str(item) for item in must_write["lacks"])
    rubric = " ".join(r["criterion"] for r in CASES["c06-editable-for-some-read-only-for-others"]["rubric"])
    assert "editors" in rubric and "viewers" in rubric


def _rows(case: str, document: str) -> list[dict[str, str]]:
    results = CASES[case]["tool_results"]["knowledge_get"]
    for result in results if isinstance(results, list) else [results]:
        if result["document"] == document:
            return list(csv.DictReader(io.StringIO(result["text"])))
    raise AssertionError(f"{case} has no {document}")


def _states(case: str, shown: str) -> bool:
    """The case states the figure `shown`: a pattern of its `must_write` matches it, or its rubric names it (a
    page may compute its figures, which the judge checks until the render check exists, S97-04)."""
    assert_ = CASES[case]["assert"]
    items = [i for spec in assert_.get("must_write") or [] for i in spec.get("contains") or []]
    patterns = [re.compile(i["regex"]) if isinstance(i, dict) else re.compile(re.escape(i)) for i in items]
    exact = " ".join(r["criterion"] for r in CASES[case].get("rubric") or [] if "exactly" in r["criterion"])
    figures = [p for p in patterns if p.pattern[:1].isdigit()]
    return any(p.search(shown) for p in figures) or shown in exact


def _margins(
    rows: list[dict[str, str]], keys: tuple[str, str, str, str], fx: float = 1.0
) -> dict[str, float]:
    grade, rate, cost, days = keys
    by: dict[str, float] = {}
    for row in rows:
        by[row[grade]] = (
            by.get(row[grade], 0.0) + (float(row[rate]) - float(row[cost])) * float(row[days]) * fx
        )
    return by


def _shown(value: float) -> str:
    return f"{value:,.0f}".replace(",", " ")


def test_the_figures_a_case_asserts_are_the_ones_its_input_gives() -> None:
    eur = ("grade", "day_rate_eur", "daily_cost_eur", "days_billed")
    c01 = "c01-margin-by-grade-from-a-spreadsheet"
    q4 = _rows(c01, "margins-q4.csv")
    by = _margins(q4, eur)
    total = sum(by.values())
    revenue = sum(float(r["day_rate_eur"]) * float(r["days_billed"]) for r in q4)
    for shown in [_shown(total), f"{100 * total / revenue:.1f}", *map(_shown, by.values())]:
        assert _states(c01, shown), f"c01 does not state {shown}"

    c02 = "c02-two-countries-two-currencies"
    uk = _rows(c02, "margins-uk.csv")
    gbp = ("grade", "day_rate_gbp", "daily_cost_gbp", "days_billed")
    both = total + sum(_margins(uk, gbp, 1.17).values())
    assert _states(c02, f"{both:,.2f}".replace(",", " ")), both

    c03 = "c03-the-columns-used-are-named"
    keys = ("Seniority", "Day rate", "Loaded daily cost", "Billable days")
    for value in _margins(_rows(c03, "export-staffing.csv"), keys).values():
        assert _states(c03, _shown(value)), value

    raised = sum(
        (
            float(r["day_rate_eur"]) * (1.05 if r["grade"] in ("Junior", "Confirmed") else 1)
            - float(r["daily_cost_eur"])
        )
        * float(r["days_billed"])
        for r in q4
    )
    for shown in [_shown(total), _shown(raised), _shown(raised - total)]:
        assert _states("c11-two-scenarios-side-by-side", shown), shown

    c10 = "c10-a-one-page-note"
    months = [int(r["margin_k_eur"]) for r in _rows(c10, "monthly-margin.csv")]
    assert _states(c10, f"{100 * (months[0] - months[-1]) / months[0]:.1f}")
    assert (months[0], months[-1]) == (182, 137)
