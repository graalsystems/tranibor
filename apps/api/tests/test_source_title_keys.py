# SPDX-License-Identifier: Apache-2.0
"""Source titles the person reads in her language (S63-94, as the step labels of S63-97, ADR 0236 §8).

A list read's source is titled by the server ("What waits for you", "Project {project}"); `_list_title` says
it as a catalogue key plus parameters. The console's two catalogues must hold every key it can emit, and the
English one must say what `title` says (the fallback and the English screen agree).
"""

from __future__ import annotations

import re

import pytest
from tranibor_api.services.conversation_platform_reads import SOURCE_PHRASES, _list_title, _run_title
from tranibor_api.services.conversation_steps import DOCS_PAGE, PRODUCT_DOCS_PAGE

from .kits.web_catalogues import catalogue as _catalogue

TOOLS = (
    "whats_waiting",
    "get_pending_decision",
    "search_work_items",
    "list_projects",
    "list_workflows",
    "project_overview",
    "describe_workflow",
    "whats_changed",
)


def _emitted() -> list[tuple[str, dict[str, str]]]:
    out = []
    for tool in TOOLS:
        for structured in ({}, {"project_name": "Billing API", "since": "2026-12-01T00:00:00Z"}):
            for arguments in ({}, {"waiting_for_human": True}):
                titled = _list_title(tool, structured, arguments, "https://c")
                if titled is not None:
                    out.append((titled[0], titled[1]))
    ticket = {"key": "REC-13", "console_url": "https://c/p/billing-api/items/w1"}
    flow = {"project": "northwind:billing-api", "project_name": "Billing API", "name": "delivery"}
    for tool, structured in (
        ("search_work_items", {"work_items": [ticket]}),
        ("search_work_items", {"work_items": [ticket, ticket]}),
        ("search_work_items", {"project_name": "Billing API", "work_items": [ticket, ticket]}),
        ("list_workflows", {"workflows": [flow]}),
        ("list_workflows", {"workflows": [flow, flow]}),
        ("list_workflows", {"workflows": [flow, {**flow, "project": "northwind:ledger"}]}),
    ):
        titled = _list_title(tool, structured, {}, "https://c")
        assert titled is not None
        out.append((titled[0], titled[1]))
    out.append(("ask.source.code_read", {"repository": "billing", "path": "api/app.py"}))
    out.append((DOCS_PAGE, {"title": "Workflows", "version": "1.2.3"}))
    out.append((PRODUCT_DOCS_PAGE, {"title": "Tables", "product": "Acme Warehouse"}))
    for repository in ("ask.source.code_searched", "ask.source.code_listed"):  # `_numbered_code`
        out.append((repository, {"repository": "northwind/billing"}))
    for structured in ({"stage": "triage", "status": "succeeded"}, {"status": "failed"}, {}):
        phrase, params = _run_title(structured)
        out.append((phrase, params))
    return out


def test_every_list_read_opens_a_page_of_the_console() -> None:
    """S63-144 (seen in production 2026-12-14): four sources of seven had no link, the searches among them."""
    for tool in TOOLS:
        page = "https://c/p/billing-api" if tool in ("project_overview", "describe_workflow") else ""
        structured = {"project_name": "Billing API", **({"console_url": page} if page else {})}
        titled = _list_title(tool, structured, {}, "https://c")
        assert titled is not None and titled[2].startswith("https://c/"), (tool, titled)


def test_a_search_opens_what_it_found_and_a_restricted_ticket_is_not_counted() -> None:
    ticket = {"key": "REC-13", "console_url": "https://c/p/billing-api/items/w1"}
    hidden = {"key": "REC-14", "console_url": "https://c/p/billing-api/items/w2", "restricted": True}
    scope = {"project_name": "Billing API", "console_url": "https://c/p/billing-api/items"}

    def titled(**structured: object) -> object:
        return _list_title("search_work_items", structured, {}, "https://c")

    found = ("ask.source.ticket_found", {"key": "REC-13"}, ticket["console_url"])
    assert titled(**scope, work_items=[ticket]) == found
    assert titled(**scope, work_items=[ticket, hidden]) == found
    none = ("ask.source.no_ticket_found_in", {"project": "Billing API"}, scope["console_url"])
    assert titled(**scope, work_items=[hidden]) == none
    assert titled(work_items=[]) == ("ask.source.no_ticket_found", {}, "https://c/projects")


def test_a_run_is_titled_by_its_stage_and_its_status_code() -> None:
    """S63-113: the run source was English text built in `_numbered`; now a key plus params like lists."""
    assert _run_title({"stage": "triage", "status": "succeeded"}) == (
        "ask.source.run",
        {"stage": "triage", "status": "succeeded"},
    )
    assert _run_title({"status": "failed"}) == ("ask.source.run_no_stage", {"status": "failed"})
    assert _run_title({}) == ("ask.source.run_no_stage", {"status": "?"}), "no status: the old question mark"
    said = SOURCE_PHRASES["ask.source.run"].format(stage="triage", status="succeeded")
    assert said == "Run triage (succeeded)"
    assert SOURCE_PHRASES["ask.source.run_no_stage"].format(status="failed") == "Run (failed)"


@pytest.mark.parametrize("catalogue", ["en.ts", "fr.ts"])
def test_every_run_status_has_its_words_in_both_catalogues(catalogue: str) -> None:
    from tranibor_contracts import RunStatus

    held = _catalogue(catalogue)
    wanted = [f"ask.source.status.{s.value}" for s in RunStatus]
    missing = [key for key in wanted if key not in held]
    assert not missing, f"{catalogue} lacks {missing}"


@pytest.mark.parametrize("catalogue", ["en.ts", "fr.ts"])
def test_every_key_a_source_title_can_carry_exists_in_both_catalogues(catalogue: str) -> None:
    held = _catalogue(catalogue)
    missing = sorted(set(SOURCE_PHRASES) - set(held))
    assert not missing, f"{catalogue} lacks the source title keys {missing}"
    emitted = _emitted()
    assert {key for key, _ in emitted} == set(SOURCE_PHRASES), "every phrase is emitted, every key is listed"
    for key, params in emitted:
        assert set(re.findall(r"\{(\w+)\}", held[key])) == set(params), (catalogue, key, params)


def test_the_english_catalogue_says_what_the_title_says() -> None:
    held = _catalogue("en.ts")
    assert {k: held[k] for k in SOURCE_PHRASES} == SOURCE_PHRASES


def test_the_french_messages_keep_the_placeholders_of_the_english_ones() -> None:
    fr = _catalogue("fr.ts")
    for key, english in SOURCE_PHRASES.items():
        assert fr[key] != english or not re.sub(r"\{\w+\}", "", english).strip(), key
        assert set(re.findall(r"\{(\w+)\}", fr[key])) == set(re.findall(r"\{(\w+)\}", english)), key
