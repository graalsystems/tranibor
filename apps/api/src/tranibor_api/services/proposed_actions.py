# SPDX-License-Identifier: Apache-2.0
"""What earlier stages proposed and did not see settle, told to the next one (ADR 0251 §4, S90-11).

The orchestrator's `prepare_stage` reads it, as it reads the other services it needs.

A run that proposes an action through a tool may end before a person decides: the action then settles after
its run, and nothing told the next stage. The next stage's context pack now lists the actions of the work
item's earlier runs that were still unsettled when their run ended, with what became of them since and, for
a rejection, the reason the person wrote. The reason is a person's words: the injection guard reads it as it
reads the memories (`injection_guard.run_sources`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from tranibor_contracts import ProposedAction

from ..db.models import Action, Run

#: The most actions one pack lists, the most recent kept: the schema's `maxItems`.
MOST = 20
#: The statuses after which nothing moves the action by itself (ADR 0149 §5 for `in_doubt`).
SETTLED = frozenset({"succeeded", "failed", "rejected", "in_doubt"})


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None or moment.tzinfo is not None:
        return moment
    return moment.replace(tzinfo=UTC)


def _reason(decisions: list[dict[str, Any]] | None) -> str | None:
    for entry in reversed(decisions or []):
        if entry.get("decision") == "reject" and str(entry.get("reason") or "").strip():
            return str(entry["reason"]).strip()
    return None


def unseen(status: str, settled_at: datetime | None, run_ended_at: datetime | None) -> bool:
    """Whether the run that proposed the action did not see it settle: it was still unsettled when the run
    ended (or the run has not ended), or it settled after."""
    ended, settled = _aware(run_ended_at), _aware(settled_at)
    if ended is None or status not in SETTLED:
        return True
    return settled is None or settled >= ended


async def proposed_actions(session: Any, work_item_id: str, run_id: str) -> list[ProposedAction]:
    """The actions the work item's earlier runs proposed through a tool and did not see settle, oldest
    first."""
    rows = (
        await session.execute(
            select(Action, Run.stage_role, Run.ended_at)
            .join(Run, Run.id == Action.run_id)
            .where(Action.work_item_id == work_item_id, Action.origin == "tool", Action.run_id != run_id)
            .order_by(Action.created_at.desc())
        )
    ).all()
    told: list[ProposedAction] = []
    for action, stage, ended_at in rows:
        if not unseen(action.status, action.finished_at or action.updated_at, ended_at):
            continue
        told.append(
            ProposedAction(
                action=action.id,
                title=action.title,
                status=action.status,
                stage=stage,
                reason=_reason(action.decisions) if action.status == "rejected" else None,
                error=action.error if action.status in ("failed", "in_doubt") else None,
            )
        )
        if len(told) == MOST:
            break
    return list(reversed(told))
