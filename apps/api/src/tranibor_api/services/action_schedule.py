# SPDX-License-Identifier: Apache-2.0
"""An approved action may leave at a date its approver chose (ADR 0398, S100-24).

A workflow's `not_before` holds the PROPOSAL of an action until a date: the approval then falls on that day.
`send_at` is the approver's: they read and approve today what leaves later, in their name if the service
answers a person only (ADR 0385).

Until it leaves, the action is `approved` with its `send_at`: a committed row, and no workflow. The relay of
approved actions (ADR 0085) starts it once its date has come (`action_relay`), the only way it leaves. So
whatever ends it before that date ends it by writing the row: an approver's rejection (`actions.decide`), or
the end of its work item (`ended_actions`).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import ColumnElement, and_, or_, select
from tranibor_contracts import ActionOrigin, ActionStatus

from ..db.models import Action, Project, WorkItem
from ..errors import unprocessable

#: How far ahead an action may be sent: an approval given longer ago says little of what leaves.
MAX_AHEAD: Final = timedelta(days=90)


def aware(moment: datetime) -> datetime:
    """The instant with its zone: SQLite gives a date back without one."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def scheduled(action: Action) -> bool:
    """Whether the action is approved and has not left: it waits for its date, or its work item to resume."""
    return action.status == ActionStatus.APPROVED.value and action.send_at is not None


def refuse_the_date(action: Action, decision: str, send_at: datetime, now: datetime) -> None:
    """422 for a date nothing could honour."""
    if decision != "approve":
        raise unprocessable("`send_at` goes with an approval only")
    if action.origin == ActionOrigin.TOOL.value and action.run_id is not None:
        raise unprocessable(
            "an agent's run waits for what this call answers: it leaves once approved, not at a date"
        )
    if action.imported:
        raise unprocessable("an action of a demonstration import plays nothing: it has no date to leave at")
    if send_at <= now:
        raise unprocessable("`send_at` is past: approve without a date to send it now")
    if send_at > now + MAX_AHEAD:
        raise unprocessable(f"`send_at` is more than {MAX_AHEAD.days} days ahead")


def date_of(decisions: Iterable[dict[str, Any]]) -> datetime | None:
    """When an action these approvals release leaves: the latest date an approver asked, so that nobody's is
    cut short; None when nobody asked one."""
    asked = [
        aware(datetime.fromisoformat(str(d["send_at"])))
        for d in decisions
        if d.get("decision") == "approve" and d.get("send_at")
    ]
    return max(asked, default=None)


def due(now: datetime) -> ColumnElement[bool]:
    """The condition of an approved action the relay may start: no date, or a date that has come while its
    project is active and its work item open and not paused. A person who pauses it holds what it sends."""
    archived = select(Project.id).where(Project.id == Action.project_id, Project.status == "archived")
    held = select(WorkItem.id).where(
        WorkItem.id == Action.work_item_id, or_(WorkItem.paused.is_(True), WorkItem.closed_at.is_not(None))
    )
    return or_(Action.send_at.is_(None), and_(Action.send_at <= now, ~archived.exists(), ~held.exists()))
