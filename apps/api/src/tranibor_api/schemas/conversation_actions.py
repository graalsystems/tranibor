# SPDX-License-Identifier: Apache-2.0
"""Conversation actions (ADR 0139 point 5): the DTOs of `/me/conversations/{id}/actions`."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import StringConstraints

from .base import Dto

ActionStatus = Literal["proposed", "confirmed", "executed", "refused", "expired", "governed"]


class ActionLine(Dto):
    """One line of a proposal's preview: a label and its value, in plain words."""

    label: str
    value: str


class ActionFormField(Dto):
    """A field of the form a proposal offers (from the workflow's `metadata.inputs`)."""

    name: str
    label: str
    type: str = "string"
    required: bool = False
    #: What the model filled, else the workflow's default; the person edits it.
    value: Any = None
    description: str | None = None
    #: The values a field may take, when the workflow lists them.
    options: list[Any] | None = None
    format: str | None = None


class ActionForm(Dto):
    """The editable part of a proposal: the work item's title and its fields. What the person changes is
    sent with the confirmation, which validates it again."""

    title: str
    title_max: int
    fields: list[ActionFormField]


class ActionPreview(Dto):
    """What a proposal does, built by the server in plain words: never a tool name nor JSON (ADR 0158,
    amended, S63-63)."""

    title: str
    lines: list[ActionLine]
    form: ActionForm | None = None
    warnings: list[str]
    #: The proposal inherits the mark of a restricted knowledge base the discussion read.
    restricted: bool = False


class ActionReceipt(Dto):
    """What was done, once it is: `text` ("Created LEG-88") and where to open it (a console path)."""

    text: str
    href: str | None = None


class ConversationAction(Dto):
    id: str
    conversation_id: str
    need: str
    operation: str
    arguments: dict[str, Any]
    summary: str
    status: ActionStatus
    #: `write` (a write need's operation) or `launch` (the start of a project's workflow, ADR 0158).
    kind: Literal["write", "launch"] = "write"
    #: For a launch: the project and the workflow the proposal names.
    target: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    #: What the source's preview of the write returned at the proposal, when it serves one.
    diff: dict[str, Any] | None = None
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None
    executed_at: datetime | None = None
    #: Why the person refused it (ADR 0154 §7); null when it was not refused, or refused without a reason.
    refusal_reason: str | None = None
    #: The proposal in plain words, built from the stored proposal (S63-63).
    preview: ActionPreview | None = None
    #: Set once the action is executed.
    receipt: ActionReceipt | None = None
    created_at: datetime


class ConversationActionRefusal(Dto):
    """Why a proposed write or launch is refused: never blank (surrounding spaces do not count)."""

    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ConversationActionConfirmation(Dto):
    """What the person changed on a proposal's form before confirming it (S63-61): the work item's title and
    its fields, which replace the proposed ones whole. Absent: the proposal as it was made."""

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = (
        None
    )
    fields: dict[str, Any] | None = None


class ConversationActionList(Dto):
    items: list[ConversationAction]
