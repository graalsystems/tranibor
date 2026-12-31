# SPDX-License-Identifier: Apache-2.0
"""The card the source of a two-step write makes (S63-186, ADR 0284 amended): shown whole, or not at all."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_api.db.models import ConversationAction
from tranibor_api.schemas.conversation_actions import Phrase
from tranibor_api.services.action_preview import preview_of, receipt_of, summary_phrase_of
from tranibor_api.services.source_card import CELL_MAX, ITEMS_MAX, ROWS_MAX, VALUE_MAX, card_of

CARD: dict[str, Any] = {
    "title": {"en": "Archive 3 companies", "fr": "Archiver 3 fiches"},
    "lines": [{"label": {"en": "Reason", "fr": "Motif"}, "value": "Duplicates"}],
    "groups": [
        {"title": {"en": "Client → Archived"}, "items": ["Contoso", "Northwind"]},
        {"title": "Prospect → Archived", "items": ["Fabrikam"]},
    ],
}


TABLE: dict[str, Any] = {
    "columns": [{"en": "Company", "fr": "Entreprise"}, "State"],
    "rows": [
        ["Northwind", {"value": {"en": "Archived", "fr": "Fini"}, "before": "Client"}],
        ["Contoso", "Client"],
    ],
}


def write(diff: dict[str, Any] | None, **fields: Any) -> ConversationAction:
    base: dict[str, Any] = {
        "org_id": "o",
        "conversation_id": "c",
        "user_id": "u",
        "need": "crm",
        "operation": "bulk_update_records",
        "arguments": {"ids": ["1", "2", "3"], "set": {"state": 2}},
        "summary": "s",
        "status": "proposed",
        "kind": "write",
        "target": {"source": "crm", "effects": ["destructive"]},
        "diff": diff,
    }
    return ConversationAction(**(base | fields))


def test_the_sources_card_is_the_card_and_its_arguments_are_details() -> None:
    preview = preview_of(write({"status": "nothing is written yet", "card": CARD}))
    assert (preview.title, preview.title_i18n) == ("Archive 3 companies", {"fr": "Archiver 3 fiches"})
    assert [(line.label, line.value) for line in preview.lines] == [
        ("Where", "Crm"),
        ("Reason", "Duplicates"),
    ]
    assert preview.lines[1].label_i18n == {"fr": "Motif"} and preview.lines[1].value_i18n == {}
    assert [(g.title, g.items) for g in preview.groups] == [
        ("Client → Archived", ["Contoso", "Northwind"]),
        ("Prospect → Archived", ["Fabrikam"]),
    ]
    # what is sent stays readable, and the platform's own warning does not depend on the source
    assert [(line.label, line.value) for line in preview.details] == [
        ("Action", "bulk_update_records"),
        ("Ids", "1, 2, 3"),
        ("Set", "State: 2"),
    ]
    assert preview.warnings == ["Cannot be undone."]


def test_a_pending_line_and_the_receipt_say_the_sources_title() -> None:
    said = summary_phrase_of(write({"card": CARD}))
    assert said == Phrase(
        key="title.write.other",
        params={"title": "Archive 3 companies"},
        i18n={"fr": {"title": "Archiver 3 fiches"}},
    )
    receipt = receipt_of(write({"card": CARD}, status="executed", result={}))
    assert receipt is not None and receipt.text == "Done: Archive 3 companies"
    assert receipt.phrase is not None and receipt.phrase.i18n == {"fr": {"operation": "Archiver 3 fiches"}}


def test_a_card_may_show_a_difference_and_a_table_of_records() -> None:
    """S63-187: a value beside the one it replaces, a row for each record, and what is done to them all."""
    line = {"label": "Town", "value": "Lyon", "before": {"en": "(none)", "fr": "(aucune)"}}
    preview = preview_of(
        write({"card": {"title": "Change", "lines": [line], "table": TABLE, "effect": "change"}})
    )
    told = preview.lines[1]
    assert (told.before, told.before_i18n, told.value) == ("(none)", {"fr": "(aucune)"}, "Lyon")
    assert preview.effect == "change" and preview.table is not None
    assert [(c.label, c.label_i18n) for c in preview.table.columns] == [
        ("Company", {"fr": "Entreprise"}),
        ("State", {}),
    ]
    assert [[(cell.before, cell.value) for cell in row] for row in preview.table.rows] == [
        [(None, "Northwind"), ("Client", "Archived")],
        [(None, "Contoso"), (None, "Client")],
    ]
    dumped = preview.model_dump(mode="json")
    assert dumped["table"]["rows"][1][1] == {"value": "Client"} and "before" not in dumped["lines"][0]


@pytest.mark.parametrize(
    "broken",
    [
        "a text",
        {},
        {"title": {"fr": "Sans anglais"}},
        {**CARD, "html": "<b>x</b>"},
        {**CARD, "lines": [{"label": "Note", "value": "x" * (VALUE_MAX + 1)}]},
        {**CARD, "groups": [{"title": "Deletes", "items": ["x"] * (ITEMS_MAX + 1)}]},
        {**CARD, "groups": [{"title": "Deletes", "items": ["x"] * 300}] * 2},
        {**CARD, "groups": [{"title": "Deletes", "items": []}]},
        {**CARD, "effect": "explode"},
        {**CARD, "table": {"columns": ["A", "B"], "rows": [["x"]]}},
        {**CARD, "table": {"columns": ["A"], "rows": []}},
        {**CARD, "table": {"columns": ["A"], "rows": "x"}},
        {**CARD, "table": {"columns": ["A"], "rows": [["x"]] * (ROWS_MAX + 1)}},
        {**CARD, "table": {"columns": ["A"], "rows": [["x" * (CELL_MAX + 1)]]}},
        {**CARD, "table": {"columns": ["A"], "rows": [[{"value": "x", "before": 3}]]}},
    ],
)
def test_a_card_that_is_not_whole_is_not_a_card(broken: Any) -> None:
    """Never cut: the person would confirm what they were not shown. The fields beside it are shown."""
    assert card_of({"card": broken}) is None
    preview = preview_of(write({"card": broken, "deletes": "3 companies"}))
    assert preview.title == "Bulk update records" and preview.groups == [] and preview.details == []
    assert [line.label for line in preview.lines] == ["Where", "Ids", "Set", "Would change: deletes"]


def test_a_preview_without_a_card_is_shown_as_before() -> None:
    preview = preview_of(write({"points": 3}))
    assert preview.lines[-1].label == "Would change: points"
    dumped = preview.model_dump(mode="json")
    assert (
        not {"groups", "details", "table", "effect"} & set(dumped) and "label_i18n" not in dumped["lines"][0]
    )
