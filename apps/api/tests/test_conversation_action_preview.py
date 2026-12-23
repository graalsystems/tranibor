"""Proposal cards in plain words (S63-63): the server-built preview, the receipt, the cancel reason.

The preview is built from the stored proposal, never by the model, for each kind a discussion proposes: a
bound launch, a work item with a form, an action on a work item, a save to a ticket and a connector's write.
What the person reads carries no tool name, no operation name and no JSON.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.db.models import ConversationAction
from tranibor_api.schemas.conversation_actions import ActionPreview, ActionReceipt, Phrase
from tranibor_api.services.action_preview import (
    RECEIPT_ASKED,
    humanise,
    preview_of,
    receipt_of,
    summary_phrase_of,
)

from .kits.assistant_install import offline  # noqa: F401
from .kits.conversation_proposals import (
    FORM,
    MARKDOWN,
    ME,
    _confirm,
    _conversation,
    _propose,
    _ready,
    _set_up,
)
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

#: What a person must never read on a card.
BANNED = (
    "{",
    "}",
    "[",
    "]",
    "__",
    "propose_",
    "create_work_item",
    "item_action",
    "save_to_ticket",
    "comment_work_item",
    "tranibor",
)


def words(preview: ActionPreview) -> list[str]:
    """Every string the card shows."""
    found = [preview.title, *preview.warnings]
    for line in preview.lines:
        found += [line.label, line.value]
    if preview.form is not None:
        found += [preview.form.title]
        for field in preview.form.fields:
            found += [field.label, *([field.description] if field.description else [])]
    return found


def assert_plain(preview: ActionPreview) -> None:
    for text in words(preview):
        for banned in BANNED:
            assert banned not in text, f"{banned!r} in {text!r}"


def _row(**fields: Any) -> ConversationAction:
    base: dict[str, Any] = {
        "org_id": "o",
        "conversation_id": "c",
        "user_id": "u",
        "need": "tranibor",
        "operation": "x",
        "arguments": {},
        "summary": "s",
        "status": "proposed",
        "kind": "write",
    }
    return ConversationAction(**(base | fields))


def test_humanise_turns_a_technical_name_into_words() -> None:
    assert humanise("create_issue") == "Create issue"
    assert humanise("dueDate") == "Due date"
    assert humanise("jira.create-issue") == "Jira create issue"


def test_a_connectors_write_reads_as_lines_and_the_sources_own_preview() -> None:
    action = _row(
        need="jira",
        operation="create_issue",
        arguments={"summary": "Late supplier", "labels": ["ops", "urgent"], "assignee": {"name": "Claire"}},
        diff={"text": "A new issue ACME-1 would be created"},
        summary='jira: create_issue(summary="Late supplier")',
    )
    preview = preview_of(action)
    assert preview.title == "Create issue"
    lines = {line.label: line.value for line in preview.lines}
    assert lines["Summary"] == "Late supplier" and lines["Labels"] == "ops, urgent"
    assert lines["Assignee"] == "Name: Claire"
    assert lines["What would change"] == "A new issue ACME-1 would be created"
    assert not preview.restricted and preview.form is None
    assert_plain(preview)
    structured = preview_of(_row(need="jira", operation="create_issue", diff={"points": 3, "state": "open"}))
    assert {line.label: line.value for line in structured.lines}["Would change: points"] == "3"
    # S63-113: the label and the title are keyed too, English kept as the fallback.
    changed = next(line for line in structured.lines if line.label == "Would change: points")
    assert (changed.label_key, changed.label_params) == ("label.would_change", {"field": "points"})
    assert structured.title_phrase == Phrase(key="title.write.create", params={"object": "issue"})
    unknown = preview_of(_row(need="jira", operation="reticulateSplines"))
    assert unknown.title_phrase == Phrase(key="title.write.other", params={"title": "Reticulate splines"}), (
        "an unknown verb is said as it is (S63-126), never as the stored summary"
    )
    assert preview_of(_row(need="jira", operation="archive")).title_phrase == Phrase(
        key="title.write.other", params={"title": "Archive"}
    ), "a verb with no object"
    assert_plain(structured)


def test_a_governed_write_says_it_waits_for_an_approval() -> None:
    preview = preview_of(_row(need="jira", operation="create_issue", status="governed"))
    assert preview.warnings == ["A person with the right approves it in the console before it runs."]


def test_a_source_write_warns_it_cannot_be_undone_and_reaches_outside() -> None:
    """A write of a connector opened to Ask (S63-121) carries its effects (ADR 0253) as warnings, keyed."""
    both = preview_of(
        _row(
            need="jira",
            operation="delete_issue",
            target={"source": "jira", "effects": ["destructive", "external"]},
        )
    )
    assert both.warnings == ["Cannot be undone.", "Reaches people or systems outside the organisation."]
    assert [p.key for p in both.warning_phrases] == ["warning.cannot_be_undone", "warning.external"]
    plain = preview_of(_row(need="jira", operation="create_issue", target={"source": "jira", "effects": []}))
    assert plain.warnings == [] and plain.title == "Create issue"


def test_a_source_named_tranibor_is_previewed_as_a_write() -> None:
    action = _row(
        need="tranibor",
        operation="create_work_item",
        arguments={"summary": "x"},
        target={"source": "tranibor", "effects": []},
    )
    preview = preview_of(action)
    assert preview.form is None and preview.lines[0].value == "Tranibor", "not the platform's work item card"


def test_a_bound_launch_reads_as_a_start_with_its_inputs() -> None:
    action = _row(
        need="legal_review",
        operation="start",
        kind="launch",
        arguments={"title": "NDA for Acme", "inputs": {"due_date": "2026-12-24", "urgent": True}},
        target={"project": "legal", "workflow": "contract-review"},
    )
    preview = preview_of(action)
    assert preview.title == "Start contract review in legal" and preview.form is None
    lines = {line.label: line.value for line in preview.lines}
    assert lines["Title"] == "NDA for Acme" and lines["Due date"] == "2026-12-24" and lines["Urgent"] == "Yes"
    assert_plain(preview)


def test_a_task_launch_reads_as_its_description_its_question_and_where_it_comes_back() -> None:
    """S63-94: a research proposed from a discussion read "Start a workflow in a project", an empty Title, a
    raw Focus line holding the captured card, and "A ticket is created in your name": none of it is true."""
    inputs = {"question": "Is the sector overheated?", "focus": "Card: ACME, 12% up", "files": ["f-1"]}

    def task(**target: Any) -> ConversationAction:
        return _row(
            need="research",
            operation="start",
            kind="launch",
            arguments={"inputs": inputs},
            summary="Research a question in the background: Is the sector overheated?",
            target={"task": "research", "installation": "ask", **target},
        )

    def lines(preview: ActionPreview) -> dict[str, str]:
        return {line.label: line.value for line in preview.lines}

    here = preview_of(task(description="Research a question in the background.", back="conversation"))
    assert here.title == "Research a question in the background." and here.title_phrase is None
    assert lines(here) == {
        "Question": "Is the sector overheated?",
        "What happens": "It runs in the background; its result comes back in this discussion.",
    }
    assert [(line.label_key, line.value_phrase) for line in here.lines] == [
        ("label.question", None),
        ("label.what_happens", Phrase(key="value.task_happens_here")),
    ]
    shown = " ".join(words(here)).lower()
    for never in ("focus", "card", "workflow", "project", "ticket", "title", "`", "f-1"):
        assert never not in shown, f"{never!r} on the card: {shown}"
    assert_plain(here)

    translated = preview_of(
        task(
            description="Research a question in the background.",
            description_i18n={"fr": "Rechercher une question en arrière-plan."},  # lang: fr-ok
            back="conversation",
        )
    )
    assert translated.title == "Research a question in the background."
    assert translated.title_i18n == {"fr": "Rechercher une question en arrière-plan."}  # lang: fr-ok
    assert here.title_i18n == {}, "a proposal stored before S63-113 has no translation"
    # Without a description there is no title to translate: the keyed fallback stands alone.
    assert preview_of(task(description_i18n={"fr": "x"}, back="inbox")).title_i18n == {}

    inbox = preview_of(task(back="inbox"))
    assert (inbox.title, inbox.title_phrase) == ("Start a background task", Phrase(key="title.start_task"))
    assert lines(inbox)["What happens"] == "It runs in the background; its result comes back in your inbox."
    older = preview_of(task())
    assert lines(older)["What happens"] == "It runs in the background.", "a proposal stored before S63-94"
    assert "focus" not in " ".join(words(older)).lower()


def test_a_task_launch_reads_as_a_task_run_and_is_keyed() -> None:
    """S63-110: a task of an installation has no workflow and no project; the card must not say it does. Its
    title and what happens are keyed, and (S63-94) it never names the task or the assistant by code."""
    action = _row(
        need="research",
        operation="start",
        kind="launch",
        arguments={"inputs": {"topic": "Suppliers"}},
        target={"task": "research", "installation": "ask-research"},
    )
    preview = preview_of(action)
    assert preview.title == "Start a background task"
    assert "workflow" not in preview.title.lower() and "project" not in preview.title.lower()
    assert "research" not in preview.title and "`" not in preview.title, "no code name"
    assert preview.title_phrase is not None
    assert preview.title_phrase.key == "title.start_task" and preview.title_phrase.params == {}
    happens = next(line for line in preview.lines if line.label == "What happens")
    assert happens.value_phrase is not None and happens.value_phrase.key == "value.task_happens"


def test_a_boolean_input_is_keyed_as_yes_or_no() -> None:
    action = _row(
        kind="launch",
        arguments={"inputs": {"urgent": True, "confidential": False}},
        target={"project": "legal", "workflow": "contract-review"},
    )
    lines = {line.label: line for line in preview_of(action).lines}
    yes, no = lines["Urgent"].value_phrase, lines["Confidential"].value_phrase
    assert yes is not None and yes.key == "value.yes"
    assert no is not None and no.key == "value.no"


def test_a_work_item_proposal_carries_a_form_and_its_restricted_warning() -> None:
    action = _row(
        operation="create_work_item",
        kind="launch",
        arguments={"title": "Review the NDA", "fields": {"supplier": "Acme"}},
        target={
            "project": "legal",
            "project_name": "Legal",
            "workflow": "contract-review",
            "restricted_knowledge": ["hr-salaries"],
            "restricted_names": ["HR: Salaries"],
            "form": {
                "title_max": 500,
                "fields": [
                    {"name": "supplier", "type": "string", "required": True, "value": "Acme"},
                    {
                        "name": "due_date",
                        "title": "Due on",
                        "type": "string",
                        "format": "date",
                        "value": None,
                    },
                    {"name": "days", "type": "integer", "required": False, "value": 2, "enum": [1, 2, 3]},
                ],
            },
        },
    )
    preview = preview_of(action)
    assert preview.title == "Create a request in Legal › contract-review"
    assert preview.restricted
    assert preview.warnings == [
        "May contain content from “HR: Salaries”. The new ticket will be marked restricted."
    ]
    assert preview.form is not None and preview.form.title == "Review the NDA"
    by_name = {f.name: f for f in preview.form.fields}
    assert by_name["supplier"].required and by_name["supplier"].value == "Acme"
    assert by_name["supplier"].label == "Supplier", "a field without a title is humanised"
    assert by_name["due_date"].label == "Due on" and by_name["due_date"].format == "date"
    assert by_name["days"].type == "integer" and by_name["days"].options == [1, 2, 3]
    assert_plain(preview)


def test_a_pause_and_a_save_are_plain_words() -> None:
    pause = preview_of(
        _row(
            operation="item_action",
            summary="Pause REC-12 at step Screening",
            arguments={"work_item": "REC-12", "action": "pause"},
            target={"work_item_key": "REC-12", "state": "Screening"},
        )
    )
    assert pause.title == "Pause REC-12", "plain words, not the stored technical summary"
    assert pause.title_phrase == Phrase(key="title.item_action.pause", params={"ticket": "REC-12"})
    assert {line.label: line.value for line in pause.lines} == {
        "Ticket": "REC-12",
        "What": "Pause",
        "Step": "Screening",
    }
    assert_plain(pause)
    save = preview_of(
        _row(
            operation="save_to_ticket",
            summary="Save “Findings” to REC-12 as a note",
            arguments={"work_item": "REC-12", "title": "Findings", "markdown": "x" * 1000},
            target={"work_item_key": "REC-12", "path": "artefact"},
        )
    )
    lines = {line.label: line.value for line in save.lines}
    assert lines["Saved as"] == "A note on the ticket" and len(lines["Text"]) <= 300
    assert save.title == "Save a note to REC-12"
    assert save.title_phrase == Phrase(key="title.save_note", params={"ticket": "REC-12"})
    handed = preview_of(
        _row(
            operation="save_to_ticket",
            summary="Save “Findings” to REC-12 as a file",
            arguments={"work_item": "REC-12", "title": "Findings", "markdown": "x"},
            target={"work_item_key": "REC-12", "path": "handed_file"},
        )
    )
    assert handed.title_phrase == Phrase(key="title.save_file", params={"ticket": "REC-12"})
    assert_plain(save)


def test_the_receipt_says_what_was_done_and_where_to_open_it() -> None:
    made = _row(
        operation="create_work_item",
        kind="launch",
        status="executed",
        result={"work_item_id": "w1", "work_item_key": "LEG-88", "project": "legal"},
    )
    receipt = receipt_of(made)
    assert receipt is not None and receipt.text == "Created LEG-88" and receipt.href == "/p/legal/items/w1"
    assert receipt_of(_row(operation="create_work_item", kind="launch", status="proposed")) is None
    paused = receipt_of(
        _row(
            operation="item_action",
            status="executed",
            result={"work_item": "REC-12", "action": "pause"},
            target={"project": "billing", "work_item_id": "w2"},
        )
    )
    assert paused is not None and paused.text == "Paused REC-12" and paused.href == "/p/billing/items/w2"
    write = receipt_of(_row(need="jira", operation="create_issue", status="executed"))
    assert write is not None and write.text == "Done: Create issue" and write.href is None


def test_the_fixed_sentences_carry_a_key_and_their_parameters_next_to_the_english() -> None:
    """S63-95: the web renders `*_phrase` in the person's language; the English text stays, and stays equal to
    what the key says in English."""
    made = _row(
        operation="create_work_item",
        kind="launch",
        status="executed",
        result={"work_item_id": "w1", "work_item_key": "LEG-88", "project": "legal"},
    )
    receipt = receipt_of(made)
    assert receipt is not None and receipt.text == "Created LEG-88"
    assert receipt.phrase is not None
    assert (receipt.phrase.key, receipt.phrase.params) == ("receipt.created", {"key": "LEG-88"})
    paused = receipt_of(
        _row(
            operation="item_action",
            status="executed",
            result={"work_item": "REC-12", "action": "pause"},
            target={"project": "billing", "work_item_id": "w2"},
        )
    )
    assert paused is not None and paused.phrase is not None
    assert (paused.phrase.key, paused.phrase.params) == ("receipt.did.pause", {"work_item": "REC-12"})
    governed = preview_of(
        _row(need="jira", operation="create_issue", status="proposed", arguments={"summary": "x"})
    )
    assert governed.title == "Create issue"
    assert governed.title_phrase == Phrase(key="title.write.create", params={"object": "issue"})
    assert len(governed.warning_phrases) == len(governed.warnings)


def test_a_restricted_proposal_keeps_its_summary_and_says_so_by_a_flag() -> None:
    """S63-95: the English mark stays at the end of `summary` (the approver and the journal read it); the card
    strips it from its title and carries the restricted flag, a warning and its phrase."""
    from tranibor_api.services.conversation_web import MARKED_SUMMARY

    row = _row(
        operation="create_work_item",
        kind="launch",
        status="proposed",
        arguments={"title": "x"},
        summary=f"Something{MARKED_SUMMARY}",
    )
    row.tainted_restricted = True
    built = preview_of(row)
    assert MARKED_SUMMARY not in built.title
    assert built.restricted
    assert built.warning_phrases[-1].key == "warning.restricted_mark"
    assert len(built.warning_phrases) == len(built.warnings)


# ---- through the API: what the console receives ----


async def test_a_work_item_proposal_is_served_with_its_preview_and_a_receipt_after_confirming(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _set_up(client, project, offline)
    conversation = await _conversation()
    (action,) = await _propose(
        client, upstream, conversation, "propose_work_item", FORM | {"fields": {"supplier": "Acme"}}
    )
    preview = ActionPreview.model_validate(action["preview"])
    assert preview.title == f"Create a request in {project['name']} › core-simple"
    assert preview.form is not None and sorted(f.name for f in preview.form.fields) == ["days", "supplier"]
    assert action["receipt"] is None
    assert_plain(preview)

    done = await _confirm(
        client, conversation, action, {"title": "Chase hard", "fields": {"supplier": "Bob"}}
    )
    assert done.status_code == 200, done.text
    key = done.json()["result"]["work_item_key"]
    assert done.json()["receipt"] == {
        "text": f"Created {key}",
        "href": f"/p/{project['slug']}/items/{done.json()['result']['work_item_id']}",
        "phrase": {"key": "receipt.created", "params": {"key": key}},
    }


async def test_an_action_and_a_save_are_served_with_their_preview(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    item = await _ready(client, project, offline)
    conversation = await _conversation()
    (pause,) = await _propose(
        client,
        upstream,
        conversation,
        "propose_item_action",
        {"work_item": item["tracker_key"], "action": "pause"},
    )
    assert_plain(ActionPreview.model_validate(pause["preview"]))
    assert pause["preview"]["lines"][0] == {
        "label": "Ticket",
        "value": item["tracker_key"],
        "label_key": "label.ticket",
        "label_params": {},
        "value_phrase": None,
    }
    saved = await _propose(
        client,
        upstream,
        conversation,
        "save_to_ticket",
        {"work_item": item["tracker_key"], "title": "Findings", "markdown": MARKDOWN},
    )
    preview = ActionPreview.model_validate(saved[-1]["preview"])
    assert preview.lines[1].value == "Findings" and preview.lines[2].value == "A note on the ticket"
    assert_plain(preview)

    done = await client.post(f"{ME}/{conversation}/actions/{pause['id']}/confirm")
    assert done.status_code == 200, done.text
    assert done.json()["receipt"]["text"] == f"Paused {item['tracker_key']}"


@pytest.mark.parametrize("reason", ["Not now", "Wrong project", "Wrong details", "Because Claire said so"])
async def test_a_cancel_reason_is_kept_on_the_action(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, reason: str
) -> None:
    item = await _ready(client, project, offline)
    conversation = await _conversation()
    (action,) = await _propose(
        client,
        upstream,
        conversation,
        "propose_item_action",
        {"work_item": item["tracker_key"], "action": "pause"},
    )
    refused = await client.post(f"{ME}/{conversation}/actions/{action['id']}/refuse", json={"reason": reason})
    assert refused.status_code == 200, refused.text
    assert refused.json()["status"] == "refused" and refused.json()["refusal_reason"] == reason
    listed = (await client.get(f"{ME}/{conversation}/actions")).json()["items"]
    assert [a["refusal_reason"] for a in listed] == [reason], "stored, not only echoed"
    assert (await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")).status_code == 409


def test_every_verb_a_write_title_can_start_with_is_a_phrase_key() -> None:
    """S63-113: `WRITE_VERBS` and the keys `PHRASES` lists (a literal the catalogue guard reads) agree."""
    from tranibor_api.services.action_preview import PHRASES, WRITE_VERBS

    keyed = {key for key in PHRASES if key.startswith("title.write.")}
    assert keyed == {f"title.write.{v}" for v in WRITE_VERBS} | {"title.write.other"}


def test_a_task_proposals_summary_and_receipt_are_phrases_in_the_manifests_languages() -> None:
    """S63-116: the summary (`in_words`) and the receipt named the task in English whatever the person's
    language; the phrase carries the English parts with the manifest's translations beside them. The stored
    English summary (journal, approver) is untouched."""
    fr = {"fr": "Rechercher une question en arrière-plan."}  # lang: fr-ok

    def task(**target: Any) -> ConversationAction:
        return _row(
            need="research",
            operation="start",
            kind="launch",
            status="executed",
            arguments={"inputs": {"question": "Is the sector overheated?"}},
            summary="Research a question in the background: Is the sector overheated?",
            result={"work_item_key": "ASK-1", "work_item_id": "w", "project": "me"},
            target={"task": "research", "installation": "ask", **target},
        )

    asked = summary_phrase_of(task(description="Research a question in the background.", description_i18n=fr))
    assert asked == Phrase(
        key="summary.task_asked",
        params={"what": "Research a question in the background", "question": "Is the sector overheated?"},
        i18n={"fr": {"what": "Rechercher une question en arrière-plan"}},  # lang: fr-ok
    )
    assert summary_phrase_of(task()) == Phrase(
        key="summary.task_start_asked", params={"question": "Is the sector overheated?"}
    ), "no description: the keyed fallback"
    marked = task(description="Research a question in the background.", description_i18n=fr)
    marked.tainted_restricted = True
    phrase = summary_phrase_of(marked)
    assert phrase is not None and phrase.marked and phrase.key == "summary.task_asked", (
        "a marked proposal's phrase carries the mark, the web says it in the person's language"
    )
    assert asked is not None and not asked.marked

    unasked = task(description="Research a question in the background.", description_i18n=fr)
    unasked.arguments = {"inputs": {}}
    receipt = receipt_of(unasked)
    assert receipt is not None and receipt.text == "Started: Research a question in the background"
    assert receipt.phrase == Phrase(
        key="receipt.task_started",
        params={"what": "Research a question in the background"},
        i18n={"fr": {"what": "Rechercher une question en arrière-plan"}},  # lang: fr-ok
    )
    undescribed = receipt_of(task())
    assert undescribed is not None and undescribed.phrase == Phrase(
        key="receipt.created", params={"key": "ASK-1"}
    ), "a task with no description keeps the older receipt"


def test_two_receipts_of_the_same_task_say_what_each_was_asked() -> None:
    """A discussion that made the same file seven times listed seven identical lines, each the task's own
    description: a receipt says what was asked, in the person's words, on one line."""

    def started(question: str) -> ActionReceipt:
        receipt = receipt_of(
            _row(
                need="make",
                operation="start",
                kind="launch",
                status="executed",
                arguments={"inputs": {"question": question}},
                result={"work_item_key": "MAKE-1", "work_item_id": "w", "project": "me"},
                target={"task": "make", "installation": "ask", "description": "Make a file in a sandbox."},
            )
        )
        assert receipt is not None
        return receipt

    first, second = started("Review, version 4:\n  adds the bench"), started("Review, version 5: fixes")
    assert first.text == "Started: Review, version 4: adds the bench"
    assert first.phrase == Phrase(
        key="receipt.task_asked", params={"question": "Review, version 4: adds the bench"}
    )
    assert second.text == "Started: Review, version 5: fixes" and second.href == "/p/me/items/w"
    long = started("word " * 100).text
    assert long.endswith("…") and len(long) <= len("Started: ") + RECEIPT_ASKED


def test_every_kinds_summary_is_a_plain_phrase_not_the_stored_technical_text() -> None:
    """S63-126 (#2696): the pending line, the Ask home and the embedded assistant showed `action.summary`
    (`need: operation({json})`, ``start `wf` in `project` (launch)``) for every kind but a task."""
    write = _row(
        need="crm",
        operation="createIssue",
        summary='crm: createIssue({"title": "x", "labels": ["a"]})',
        arguments={"title": "x", "labels": ["a"]},
    )
    bound = _row(
        need="tranibor",
        operation="start",
        kind="launch",
        summary="start `triage-wf` in `rec` (launch): Senior dev",
        arguments={"title": "Senior dev"},
        target={"project": "rec", "workflow": "triage-wf"},
    )
    bound_named = _row(
        need="tranibor",
        operation="start",
        kind="launch",
        summary="start `triage-wf` in `rec` (launch): Senior dev",
        arguments={"title": "Senior dev"},
        target={
            "project": "rec",
            "project_name": "Recruitment",
            "workflow": "triage-wf",
            "workflow_name": "Triage",
        },
    )
    unknown = _row(need="crm", operation="frobnicate", summary='crm: frobnicate({"a": 1})')
    pause = _row(
        operation="item_action",
        summary="Pause REC-12 at step Screening",
        arguments={"work_item": "REC-12", "action": "pause"},
        target={"work_item_key": "REC-12"},
    )
    expected = {
        "write": (write, Phrase(key="title.write.create", params={"object": "issue"})),
        "bound": (
            bound,
            Phrase(key="title.start_workflow", params={"workflow": "triage wf", "project": "rec"}),
        ),
        "bound_named": (
            bound_named,
            Phrase(key="title.start_workflow", params={"workflow": "Triage", "project": "Recruitment"}),
        ),
        "unknown": (unknown, Phrase(key="title.write.other", params={"title": "Frobnicate"})),
        "pause": (pause, Phrase(key="title.item_action.pause", params={"ticket": "REC-12"})),
    }
    for name, (row, phrase) in expected.items():
        assert summary_phrase_of(row) == phrase, name
        row.tainted_restricted = True
        marked = summary_phrase_of(row)
        assert marked is not None and marked.marked and marked.key == phrase.key, name
        assert marked.model_dump(mode="json", exclude_unset=False)["marked"] is True
    assert "marked" not in phrase.model_dump(mode="json"), "additive: absent when false"


def test_the_mcp_door_reads_the_plain_title_with_the_mark_of_a_restricted_draft() -> None:
    """S63-126: `To confirm:` named the stored summary (JSON, slugs); it names the readable title."""
    from tranibor_api.services.action_preview import readable_title_of
    from tranibor_api.services.conversation_web import MARKED_SUMMARY

    row = _row(
        need="crm",
        operation="createIssue",
        summary='crm: createIssue({"title": "x"})',
        arguments={"title": "x"},
    )
    assert readable_title_of(row) == "Create issue"
    row.tainted_restricted = True
    assert readable_title_of(row) == f"Create issue{MARKED_SUMMARY}"
