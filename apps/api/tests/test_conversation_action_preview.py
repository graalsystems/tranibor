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
from tranibor_api.schemas.conversation_actions import ActionPreview
from tranibor_api.services.action_preview import humanise, preview_of, receipt_of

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
    assert_plain(structured)


def test_a_governed_write_says_it_waits_for_an_approval() -> None:
    preview = preview_of(_row(need="jira", operation="create_issue", status="governed"))
    assert preview.warnings == ["A person with the right approves it in the console before it runs."]


def test_a_bound_launch_reads_as_a_start_with_its_inputs() -> None:
    action = _row(
        need="legal_review",
        operation="start",
        kind="launch",
        arguments={"title": "NDA for Acme", "inputs": {"due_date": "2026-12-24", "urgent": True}},
        target={"project": "legal", "workflow": "contract-review"},
    )
    preview = preview_of(action)
    assert preview.title == "Start contract-review in legal" and preview.form is None
    lines = {line.label: line.value for line in preview.lines}
    assert lines["Title"] == "NDA for Acme" and lines["Due date"] == "2026-12-24" and lines["Urgent"] == "Yes"
    assert_plain(preview)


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
    assert pause.title == "Pause REC-12 at step Screening"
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
    assert pause["preview"]["lines"][0] == {"label": "Ticket", "value": item["tracker_key"]}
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
