# SPDX-License-Identifier: Apache-2.0
"""A conversation with a draft agent, turn by turn, under one trial cap (S91-28).

Each turn is a trial as ever (`start_agent_trial`): one run on a trial work item. What makes them a
conversation is a tag on those work items (`fields.trial_conversation`) and one budget: the cap of
a trial, 0.50 $, is shared by every turn of a conversation, so talking longer never spends more. The
cap is held here, by the API, from what the turns recorded; the console only displays it.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Project, Run, WorkItem
from ..schemas import AgentTrialConversation, AgentTrialTurn, TrialMessage

#: The most a whole conversation may spend, whatever the number of turns (S32-03's cap, now shared).
CONVERSATION_CAP_USD = 0.50
#: The tags a turn's work item carries beside the sample's own fields.
CONVERSATION_KEY = "trial_conversation"
TURN_KEY = "trial_turn"
BUDGET_KEY = "trial_budget_usd"
_ENDED = frozenset({"succeeded", "failed", "cancelled", "timed_out"})
_SCAN = 500


async def conversation_turns(
    session: AsyncSession, org_id: str, created_by: str | None, conversation: str
) -> list[tuple[WorkItem, str, Run | None]]:
    """The turns of one person's conversation, oldest first: work item, project slug, run.

    Only the person's own trials are looked at: another person's id cannot eat into this cap, and
    a conversation is not switched to a fresh cap by changing project (the scan is the organisation's).
    """
    rows = (
        await session.execute(
            select(WorkItem, Project.slug)
            .join(Project, Project.id == WorkItem.project_id)
            .where(Project.org_id == org_id, WorkItem.state == "trial", WorkItem.created_by == created_by)
            .order_by(WorkItem.created_at.desc())
            .limit(_SCAN)
        )
    ).all()
    mine = [(w, slug) for w, slug in rows if w.fields.get(CONVERSATION_KEY) == conversation]
    mine.sort(key=lambda row: int(row[0].fields.get(TURN_KEY, 0)))
    out: list[tuple[WorkItem, str, Run | None]] = []
    for item, slug in mine:
        run = (
            await session.execute(
                select(Run).where(Run.work_item_id == item.id).order_by(Run.attempt.desc()).limit(1)
            )
        ).scalar_one_or_none()
        out.append((item, slug, run))
    return out


def _committed(item: WorkItem, run: Run | None) -> float:
    """What a turn counts for: its spend once over and collected, its budget while it may still spend."""
    budget = float(item.fields.get(BUDGET_KEY, 0.0))
    if run is not None and run.status in _ENDED and run.spend_collected:
        return min(float(run.cost_usd), budget) if budget else float(run.cost_usd)
    return budget


def conversation_state(
    conversation: str, turns: list[tuple[WorkItem, str, Run | None]]
) -> AgentTrialConversation:
    committed = round(sum(_committed(item, run) for item, _, run in turns), 4)
    return AgentTrialConversation(
        conversation=conversation,
        cap_usd=CONVERSATION_CAP_USD,
        committed_usd=committed,
        remaining_usd=round(max(CONVERSATION_CAP_USD - committed, 0.0), 4),
        turns=[
            AgentTrialTurn(
                turn=int(item.fields.get(TURN_KEY, 0)),
                run_id=run.id if run is not None else f"{item.id}-trial-1",
                work_item_id=item.id,
                project=slug,
                budget_usd=float(item.fields.get(BUDGET_KEY, 0.0)),
                status=run.status if run is not None else "queued",
                cost_usd=float(run.cost_usd)
                if run is not None and run.status in _ENDED and run.spend_collected
                else None,
            )
            for item, slug, run in turns
        ],
    )


def tag_turn(fields: dict[str, Any], conversation: str, turn: int, budget_usd: float) -> dict[str, Any]:
    return {**fields, CONVERSATION_KEY: conversation, TURN_KEY: turn, BUDGET_KEY: budget_usd}


def with_history(body: str, history: list[TrialMessage]) -> str:
    """The new message, preceded by what was said: the draft reads it as one ticket body."""
    if not history:
        return body
    said = "\n".join(f"{'Person' if m.role == 'user' else 'You'}: {m.content}" for m in history)
    return f"Conversation so far:\n{said}\n\nNew message from the person:\n{body}"
