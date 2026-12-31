# SPDX-License-Identifier: Apache-2.0
"""Conversation actions (ADR 0139 point 5): the DTOs of `/me/conversations/{id}/actions`."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints

from .base import Dto, absent

#: `replaced`: a make proposed again in the same discussion took its place before anyone decided it (S63-153).
#: What the person may do of an expired proposal: propose it again as it was, or ask the assistant for it.
ProposalRenewal = Literal["available", "ask_again"]
ActionStatus = Literal["proposed", "confirmed", "executed", "refused", "expired", "governed", "replaced"]


class Phrase(Dto):
    """A sentence the server wrote, as a stable key and its parameters (S63-95): the web renders it through
    its own catalogue in the person's language; the English text next to it stays for the callers that read
    only that. The parameters are names and values taken from the proposal, never translated."""

    key: str
    params: dict[str, str] = Field(default_factory=dict)
    #: Parameter values the manifest of a task wrote in another language (`{"fr": {"what": "…"}}`,
    #: S63-116): the console puts the person's language over `params`, else `params` stand (English).
    i18n: dict[str, dict[str, str]] = Field(default_factory=dict, exclude_if=lambda value: not value)
    #: The proposal was drafted after a restricted read (S63-126): the console appends its mark
    #: (`warning.restricted_mark`) after the sentence, in the person's language. Absent when false.
    marked: bool = Field(default=False, exclude_if=lambda value: not value)


class ActionLine(Dto):
    """One line of a proposal's preview: a label and its value, in plain words."""

    label: str
    value: str
    #: The key of a label the server fixed ("Where"); `None` for a label made from a field's name.
    label_key: str | None = None
    #: What fills the `{placeholders}` of `label_key`'s message ("Would change: {field}", S63-113).
    label_params: dict[str, str] = Field(default_factory=dict)
    #: The value as a phrase, when the server wrote it ("You", "A ticket is created in …"); `None` when the
    #: value is the person's or the model's own words.
    value_phrase: Phrase | None = None
    #: The label and the value in other languages (`{"fr": "…"}`), as the source of a two-step write gave them
    #: on its card (S63-186); the console picks the person's language, else `label` and `value`.
    label_i18n: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)
    value_i18n: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)
    #: What `value` replaces, on a source's card (S63-187); absent when the line changes nothing.
    before: str | None = Field(default=None, exclude_if=absent)
    before_i18n: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)


#: What a source's card does to the things it shows (S63-187): the console marks them so.
ActionEffect = Literal["create", "change", "delete"]


class ActionCell(Dto):
    """A value of a table, and the one it replaces when it changes (S63-187)."""

    value: str
    value_i18n: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)
    before: str | None = Field(default=None, exclude_if=absent)
    before_i18n: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)


class ActionColumn(Dto):
    label: str
    label_i18n: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)


class ActionTable(Dto):
    """Several records of one write, a row each (S63-187); every row has a cell for every column."""

    columns: list[ActionColumn]
    rows: list[list[ActionCell]]


class ActionGroup(Dto):
    """Things a write does the same to, listed under what it does to them (S63-186): "Client → Archived" and
    the companies it is true of."""

    title: str
    title_i18n: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)
    items: list[str]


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


class ScriptChange(Dto):
    """What a make proposal changes in a recipe's script (ADR 0341 §2, S102-17): the assistant's sentence of
    what it changes in the calculation and, for a revision by edits, the unified diff the platform computed
    from the artifact's latest script to the proposed one (cut at a line, `truncated`, past 20,000
    characters). `diff` is `None` for a whole script proposed again."""

    summary: str | None = None
    diff: str | None = None
    truncated: bool = False
    #: The artifact whose script is revised, and the version whose script the edits were applied to.
    artifact: str | None = None
    version: int | None = None


class RecipeRead(Dto):
    """A source a proposed make's script reads (ADR 0334 §1): the connector and the operations it calls."""

    connector: str
    operations: list[str]


class RecipeValue(Dto):
    """One field of a proposed make's form and the value it would run with, said in words (`""`: none)."""

    name: str
    label: str
    value: str


class RecipeView(Dto):
    """What a proposed make would do, from what it proposes (S63-153): the sources its script reads, its form
    with the values, and the script itself, cut past 20,000 characters (`script_truncated`). Two proposals of
    the same make differ here, where their titles and their questions may be the same."""

    reads: list[RecipeRead] = Field(default_factory=list)
    parameters: list[RecipeValue] = Field(default_factory=list)
    script: str | None = None
    script_truncated: bool = False


class ReplacedProposal(Dto):
    """The proposal a new one replaced in the same discussion (S63-153), and when it was proposed."""

    action: str
    proposed_at: datetime


class ActionPreview(Dto):
    """What a proposal does, built by the server in plain words: never a tool name nor JSON (ADR 0158,
    amended, S63-63)."""

    title: str
    lines: list[ActionLine]
    form: ActionForm | None = None
    warnings: list[str]
    #: `title` and `warnings` as phrases (S63-95); `warning_phrases[i]` is `warnings[i]`. `title_phrase` is
    #: `None` when the title is the proposal's own summary.
    title_phrase: Phrase | None = None
    warning_phrases: list[Phrase] = Field(default_factory=list)
    #: `title` translated by language (`{"fr": "…"}`) when it is a task's own description and the task's
    #: manifest declares `i18n.<lang>.description` (S63-113); the console picks the person's language, else
    #: `title`.
    title_i18n: dict[str, str] = Field(default_factory=dict)
    #: The proposal inherits the mark of a restricted knowledge base the discussion read.
    restricted: bool = False
    #: A make that revises a recipe's script: what changes (S102-17); `None` for any other proposal.
    script_change: ScriptChange | None = None
    #: A make: the sources it reads, its form with the values and its script (S63-153); `None` otherwise.
    recipe: RecipeView | None = None
    #: The proposal this one replaced, still undecided when this one was proposed (S63-153).
    replaces: ReplacedProposal | None = None
    #: The card the source of a two-step write made (S63-186): `lines` are then its own, `groups` what the
    #: write does to a list, and `details` the operation and the arguments it is sent with.
    groups: list[ActionGroup] = Field(default_factory=list, exclude_if=lambda value: not value)
    details: list[ActionLine] = Field(default_factory=list, exclude_if=lambda value: not value)
    #: Beside them, its records as a table, and what it does to all it shows (S63-187).
    table: ActionTable | None = Field(default=None, exclude_if=absent)
    effect: ActionEffect | None = Field(default=None, exclude_if=absent)


class ActionReceipt(Dto):
    """What was done, once it is: `text` ("Created LEG-88") and where to open it (a console path)."""

    text: str
    href: str | None = None
    #: `text` as a phrase (S63-95).
    phrase: Phrase | None = None


class ConversationAction(Dto):
    id: str
    conversation_id: str
    need: str
    operation: str
    arguments: dict[str, Any]
    #: What is proposed, in plain words. After a restricted read it ends with an English mark, which is what
    #: an approver reads; `tainted_restricted` says it so the web can show the mark in the person's language.
    summary: str
    #: `summary` as a phrase (S63-116): a task's proposal, its description and question, which the console
    #: says in the person's language. `None` for the other kinds; `summary` (English, with the mark) is what
    #: the journal and an approver's text keep.
    summary_phrase: Phrase | None = Field(default=None, exclude_if=absent)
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
    #: Until when a proposal can be confirmed (S102-30); null once it is decided.
    expires_at: datetime | None = None
    #: An expired proposal no later one replaced, in a list only; null otherwise.
    renewal: ProposalRenewal | None = None
    #: Proposed after the discussion read restricted content (ADR 0238, S63-72): the web says so in the
    #: person's language. `summary` keeps the English mark for the journal and for an approver.
    tainted_restricted: bool = False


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
