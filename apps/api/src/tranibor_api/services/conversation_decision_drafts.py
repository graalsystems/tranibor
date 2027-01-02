# SPDX-License-Identifier: Apache-2.0
"""A discussion prepares the person's decision; the person decides (S63-64, ADR 0163 amended, ADR 0235).

`draft_decision(work_item, kind, answer?, reason?, values?, note?)` is offered in a discussion's own turns
ONLY when `decision_drafts.own_requests` returns, for the person, a request of the discussion's organisation
that waits for them (their own request, in a project they read, with `item:decide`: ADR 0163 point 3). With
none the tool is absent, and a call to it anyway is refused.

It deposits the same `human_requests.draft` as the MCP door's tool, by the same code (`draft_of`, `deposit`),
audited `workitem.decision.draft`, with `via.door = "ask"`. It never decides: the request stays waiting,
nothing reaches the workflow's interpreter, no `workitem.decision` is written and no `ConversationAction` of a
kind `decision` exists (ADR 0168). The person reads the draft, labelled to review, with the evidence the
answer cites, under the inline decision bar of the discussion, and the decision is their click on
`POST /work-items/{id}/decisions`: the same route, session, `auth_time` and re-authentication as the ticket
page, so an API token cannot take it (`decision_requires_session`).

The draft is announced to the console by a `turn.draft` row of the discussion's journal (ids only), which
`GET /me/conversations/{id}` reads back as the answer's `decisions`.

Drafts are capped: `DRAFTS_PER_DAY` per person and per day, counted on the audit.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.prompt_loop import LoopTool

from ..audit import record as audit
from ..db.models import AgentSessionRecord, AuditLog
from .agent_sessions import journal
from .conversation_launches import person_of
from .decision_drafts import DraftRefused, OwnRequest, deposit, draft_of, own_requests

DRAFT_DECISION: Final = "draft_decision"
#: The journal row that says a draft was left for the person in this discussion (ids, never content).
JOURNAL_DRAFT: Final = "turn.draft"
AUDIT_ACTION: Final = "workitem.decision.draft"
#: The requests the tool's description names, so a long inbox does not fill the prompt.
LISTED = 10
#: Drafts a model leaves a person in a day, all their discussions together.
DRAFTS_PER_DAY = 50
_NOT_DRAFTED = (
    "not drafted: no request of that work item waits for the person (or they may not answer it). "
    "Tell them so; nothing was drafted."
)


async def waiting_for(session: AsyncSession, record: AgentSessionRecord) -> list[OwnRequest]:
    """The requests of the discussion's organisation that wait for the person, as they are now."""
    if record.kind != "conversation" or not record.installation_id or not record.user_id:
        return []
    person = await person_of(session, record)
    if person is None:
        return []
    return await own_requests(session, person, org_id=record.org_id, limit=50)


async def offered(session: AsyncSession, record: AgentSessionRecord) -> dict[str, LoopTool]:
    """`draft_decision`, when a request waits for the person; nothing otherwise."""
    if not await waiting_for(session, record):
        return {}
    return {
        DRAFT_DECISION: LoopTool(
            DRAFT_DECISION,
            # Static (ADR 0283): which requests wait is said in the turn's focus card, which comes last, so
            # the tool's text never changes and the prompt cache's prefix holds.
            "Leave the person a DRAFT of the answer to a request that waits for them. Read what waits "
            "(without `work_item`) and the request itself (with it) with `platform_get_pending_decision` "
            "first. `approve` or "
            "`reject` (with a `reason`) for an approval, `answer` (with the `answer`) for a question, "
            "`complete` (with the form's `values`, possibly partial) or `reject` for a task. In `note` say "
            "why, citing what you read as [n]. It decides NOTHING: the person reviews the draft in the "
            "discussion and decides with their own click. Never say the decision was taken. A new draft "
            "replaces the previous one.",
            {
                "type": "object",
                "properties": {
                    "work_item": {"type": "string", "minLength": 1, "maxLength": 255},
                    "kind": {"type": "string", "enum": ["approve", "reject", "answer", "complete"]},
                    "answer": {"type": "string", "maxLength": 20000},
                    "reason": {"type": "string", "maxLength": 2000},
                    "values": {"type": "object", "description": "A task's values, as its form declares."},
                    "note": {
                        "type": "string",
                        "maxLength": 2000,
                        "description": "Why, citing sources as [n].",
                    },
                },
                "required": ["work_item", "kind"],
                "additionalProperties": False,
            },
            tier=2,
        )
    }


async def waiting_note(session: AsyncSession, record: AgentSessionRecord) -> str | None:
    """What a ticket's or project's focus card says of the requests that wait for the person (ADR 0283);
    `None` when none waits. Data of the person's own tracker, listed by key only, never by a kind's code."""
    waiting = await waiting_for(session, record)
    if not waiting:
        return None
    names = ", ".join(own.item.tracker_key for own in waiting[:LISTED])
    more = f" and {len(waiting) - LISTED} more" if len(waiting) > LISTED else ""
    return (
        f"Requests that wait for the person, as of this turn (for `{DRAFT_DECISION}`, only when they ask you "
        f"to prepare an answer; do not bring them up otherwise): {names}{more}."
    )


async def drafts_today(session: AsyncSession, user_id: str) -> int:
    since = utcnow() - timedelta(days=1)
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == AUDIT_ACTION, AuditLog.actor_id == user_id, AuditLog.ts >= since)
            )
        ).scalar_one()
    )


async def _own(session: AsyncSession, record: AgentSessionRecord, reference: str) -> OwnRequest | None:
    for own in await waiting_for(session, record):
        if reference in (own.item.id, own.item.tracker_key):
            return own
    return None


async def call(session: AsyncSession, record: AgentSessionRecord, arguments: dict[str, Any]) -> str:
    """The agent called `draft_decision`; what it reads back. Nothing is decided. The person's rights are
    read now, so a request that no longer waits for them, or that was never theirs, is refused in the words
    of one that does not exist."""
    from .conversation_origin import writes_allowed

    if not writes_allowed(record):  # S63-48: a read-only token's discussion proposes nothing
        return "not drafted: this discussion was opened with a read-only token. Nothing was drafted."
    reference = arguments.get("work_item")
    if not isinstance(reference, str) or not reference.strip():
        return "not drafted: `work_item` is the work item's key (REC-12) or its id"
    person = await person_of(session, record)
    own = await _own(session, record, reference.strip())
    if person is None or own is None:
        return _NOT_DRAFTED
    if await drafts_today(session, person.user_id) >= DRAFTS_PER_DAY:
        return (
            f"not drafted: {DRAFTS_PER_DAY} drafts a day is the limit. Tell the person; nothing was drafted."
        )
    via = {"door": "ask", "client": record.id, "agent": None, "user_agent": None}
    try:
        draft = draft_of(own.request, arguments, by=person.email or person.user_id, via=via)
        deposit(own.request, draft)
    except DraftRefused as refusal:
        return f"not drafted: {refusal}"
    await audit(
        session,
        person,
        AUDIT_ACTION,
        org_id=own.project.org_id,
        target_type="work_item",
        target_id=own.item.id,
        request_id=own.request.id,
        kind=draft["kind"],
        via=via,
    )
    await journal(session, record, JOURNAL_DRAFT, {"work_item": own.item.id, "request": own.request.id})
    return (
        f"Draft left on {own.item.tracker_key}: {draft['summary']}. NOTHING was decided: the request still "
        "waits for the person, who sees your draft labelled 'To review' under the decision bar of this "
        "discussion and decides with their own click. Tell them so, in your own words; a new draft "
        "replaces this one."
    )
