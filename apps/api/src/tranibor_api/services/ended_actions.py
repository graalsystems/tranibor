# SPDX-License-Identifier: Apache-2.0
"""An action that waits for an approval does not outlive what it was proposed for (S100-17, #3956).

A person who stops a publication expects it not to go out. The action stayed `pending_approval` after its work
item was stopped or its project archived: it stood in the approver's inbox, and an approval would start it.

What is over, for an action still waiting:

- its project is archived;
- its work item ended without success: stopped, abandoned, declined;
- its work item ended with success and the action belongs to a transition: the interpreter that waited for it
  is gone. One an agent's TOOL call proposed stays: a run may end, and its work item be delivered, before a
  person approves the write it proposed (ADR 0251).

`ended_reason` refuses the approval (`actions.decide`), `ended_ids` leaves these actions out of the inboxes,
and `end_with_the_work_item` closes them when the work item ends, with those approved for a date that has not
come (ADR 0398): stopped before it leaves, a publication does not go out. A demonstration import (ADR 0216)
runs nothing: its actions stay as they were written.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ActionOrigin, ActionStatus, StateOutcome
from tranibor_core import utcnow

from ..audit import record
from ..db.models import Action, Project, WorkItem
from ..rbac import SYSTEM
from .action_schedule import scheduled

ARCHIVED = "its project is archived"
#: Who ends the action in its decisions, as for the requests an ended work item leaves (`close_out`).
PLATFORM = "the platform"


def _moot(action: Action, outcome: str | None) -> bool:
    """Whether a work item that ended with `outcome` leaves nothing to approve in `action`."""
    return outcome != StateOutcome.SUCCESS.value or action.origin == ActionOrigin.TRANSITION.value


async def _ended(session: AsyncSession, actions: Iterable[Action]) -> dict[str, str]:
    """Why each of these waiting actions is over, by id; the others are absent."""
    from .tickets import state_read, workflow_states

    waiting = [a for a in actions if a.status == ActionStatus.PENDING_APPROVAL.value and not a.imported]
    if not waiting:
        return {}
    projects = {a.project_id for a in waiting}
    archived = set(
        (
            await session.execute(
                select(Project.id).where(Project.id.in_(projects), Project.status == "archived")
            )
        ).scalars()
    )
    wanted = {a.work_item_id for a in waiting if a.work_item_id and a.project_id not in archived}
    items: dict[str, WorkItem] = {}
    if wanted:
        rows = await session.execute(
            select(WorkItem).where(WorkItem.id.in_(wanted), WorkItem.closed_at.is_not(None))
        )
        items = {item.id: item for item in rows.scalars()}
    states = await workflow_states(session, list(items.values())) if items else {}
    over: dict[str, str] = {}
    for action in waiting:
        if action.project_id in archived:
            over[action.id] = ARCHIVED
            continue
        item = items.get(action.work_item_id or "")
        if item is None:
            continue
        display, outcome = state_read(item, states[item.id].get(item.state))
        if _moot(action, outcome):
            over[action.id] = f"its work item ended ({display})"
    return over


async def ended_reason(session: AsyncSession, action: Action) -> str | None:
    """Why nobody may approve this waiting action any more, or `None`."""
    return (await _ended(session, [action])).get(action.id)


async def ended_ids(session: AsyncSession, actions: Iterable[Action]) -> set[str]:
    """Those of these actions that wait for nobody any more: an inbox leaves them out."""
    return set(await _ended(session, actions))


async def end_with_the_work_item(
    session: AsyncSession, project: Project, item: WorkItem, outcome: str
) -> int:
    """The work item just ended with `outcome`: its waiting actions, and those approved for later that did not
    leave, are rejected in the platform's name, with the reason and an audit line each. No interpreter is
    told: the one that waited is ending. Idempotent: a replayed `close_out` finds none waiting. A pass that
    begins again proposes its own (`recurrence`)."""
    if item.imported:
        return 0
    rows = list(
        (
            await session.execute(
                select(Action)
                .where(
                    Action.work_item_id == item.id,
                    or_(
                        Action.status == ActionStatus.PENDING_APPROVAL.value,
                        and_(Action.status == ActionStatus.APPROVED.value, Action.send_at.is_not(None)),
                    ),
                )
                .with_for_update()
            )
        ).scalars()
    )
    ended = 0
    for action in rows:
        if not _moot(action, outcome):
            continue
        was = action.status
        before = "the action left" if scheduled(action) else "anybody approved the action"
        reason = f"the work item ended in `{item.state}` before {before}"
        entry: dict[str, Any] = {
            "by": PLATFORM,
            "decision": "reject",
            "reason": reason,
            "at": utcnow().isoformat(),
        }
        # Compare-and-set, as `decide`: an approval that won the race is kept.
        done = await session.execute(
            update(Action)
            .where(Action.id == action.id, Action.status == was)
            .values(
                status=ActionStatus.REJECTED.value,
                decisions=[*(action.decisions or []), entry],
                updated_at=utcnow(),
            )
            .execution_options(synchronize_session=False)
        )
        if done.rowcount != 1:  # type: ignore[attr-defined]
            continue
        await session.refresh(action)
        await record(
            session,
            SYSTEM,
            "action.end",
            org_id=project.org_id,
            target_type="action",
            target_id=action.id,
            work_item_id=item.id,
            status=action.status,
            reason=reason,
        )
        ended += 1
    return ended
