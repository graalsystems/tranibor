# SPDX-License-Identifier: Apache-2.0
"""Pause, resume and stop a work item with the rights of a principal (S47-14).

One place for the console's action and for a signed tracker comment (ADR 0102): the same permission,
the same signal, the same audit row. A stop also stops the run in flight, with the same reason
(ADR 0142 §3); a pause leaves it running and holds the next stage."""

from __future__ import annotations

from typing import Literal

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Control, EventType, StateOutcome
from tranibor_core import WorkflowEngine, utcnow

from ..audit import record
from ..db.models import Project, WorkItem
from ..errors import ApiError, forbidden
from ..rbac import Permission, Principal
from ..temporal import InterpreterNotRunningError, deliver_control
from .definitions import work_item_workflow, workflow_model
from .ended_actions import end_with_the_work_item
from .events import persist_event
from .pending_requests import open_requests, supersede_parking_requests
from .run_cancel import cancel_current_runs
from .usage_activity import record_activity

#: The reason a run stopped with its work item carries when the stop gave none.
STOPPED_WITH_ITS_WORK_ITEM = "the work item was stopped"

#: The code of the refusal to replay a work item whose budget is spent.
BUDGET_SPENT = "budget_spent"

ControlAction = Literal["pause", "resume", "stop"]


async def apply_control(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem,
    org_slug: str,
    action: ControlAction,
    reason: str | None,
    channel: str | None,
) -> None:
    """Signal the interpreter, update `item.paused` and audit `workitem.<action>`.

    Raises `forbidden` without ITEM_CONTROL, and re-raises `InterpreterNotRunningError` for the caller to
    word. `channel` (`tracker`) is recorded in the audit row when given."""
    if not principal.can(Permission.ITEM_CONTROL, org_slug, project.slug):
        raise forbidden("controlling a work item needs at least the developer role")
    await _signal(session, principal, project, item, action, reason, channel)


async def _signal(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem,
    action: ControlAction,
    reason: str | None,
    channel: str | None,
) -> None:
    control = Control(action=action, reason=reason, by=principal.email)
    await deliver_control(project.slug, item.tracker_key, control)
    item.paused = action == "pause"
    if action == "stop":
        await cancel_current_runs(
            session, principal, item, reason or STOPPED_WITH_ITS_WORK_ITEM, channel="work_item"
        )
    extra = {"channel": channel} if channel else {}
    await record(
        session,
        principal,
        f"workitem.{action}",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        reason=reason,
        **extra,
    )


async def stop_for_the_platform(
    session: AsyncSession, principal: Principal, project: Project, item: WorkItem, reason: str
) -> None:
    """Stop an open work item on the platform's own decision (the stale sweep of a space, ADR 0348 §9), by the
    path a person's stop takes: never started, it closes here (`stop_before_start`); its interpreter is
    signalled and its run in flight stopped (`apply_control`'s, without a person's permission to check); an
    interpreter that already ended leaves it to close here (`stop_orphaned`). `principal` is the platform's,
    written in the audit row. An eval matrix's work item is not one of these: the caller leaves it out."""
    if item.temporal_wf_id is None:
        await stop_before_start(session, principal, project, item, reason)
        return
    try:
        await _signal(session, principal, project, item, "stop", reason, None)
    except InterpreterNotRunningError:
        await stop_orphaned(session, principal, project, item, reason)


#: The reason a stopped work item's move to its end state carries on its timeline.
STOPPED_BEFORE_START = "stopped before it started"


async def stop_before_start(
    session: AsyncSession, principal: Principal, project: Project, item: WorkItem, reason: str | None
) -> None:
    """Stop a work item no interpreter ever ran (ADR 0308 §6): there is nothing to signal, so it closes here.

    It takes the state a stopped work item ends in (`WorkflowEngine.stopped_state`: the workflow's abandon
    state, else its first terminal state of outcome `cancelled`), as `close_out` does for a running one; a
    workflow that declares neither keeps the state, and the closed work item reads as stopped. The timeline
    says it (`state_changed`, `closed`), and the audit row is the console's `workitem.stop`. Starting it
    was asked nowhere, so nothing else is undone: no run, no request, no interpreter. The caller checked
    `ITEM_CONTROL`."""
    await _close_stopped(session, principal, project, item, reason, STOPPED_BEFORE_START, before_start=True)


#: The reason an orphaned work item's move to its end state carries on its timeline.
STOPPED_ORPHANED = "stopped: its interpreter had already ended"


async def stop_orphaned(
    session: AsyncSession, principal: Principal, project: Project, item: WorkItem, reason: str | None
) -> None:
    """Stop an open work item whose interpreter ended without closing it: nothing receives the signal, so it
    closes here, as `stop_before_start` does.

    A work item left open by an interpreter that is gone (an old workflow version's, a failed one) could only
    be stopped by starting it again, which ran its agents first. On prod, 2026-12-21, fifteen findings of
    learning-dev v5 waited for a person this way, and `stop` answered 409 for each. Its open requests are
    closed with it (nobody will act on them) and its runs, if any are still recorded as running, cancelled.
    The caller checked `ITEM_CONTROL`."""
    for row in await open_requests(session, item.id):
        row.decided_at = utcnow()
        row.decided_by = principal.email
        row.decision = {"approved": False, "superseded": "the work item was stopped"}
    await cancel_current_runs(session, principal, item, reason or STOPPED_ORPHANED, channel="work_item")
    await _close_stopped(session, principal, project, item, reason, STOPPED_ORPHANED, orphaned=True)


async def _close_stopped(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem,
    reason: str | None,
    why: str,
    **audit: bool,
) -> None:
    engine = WorkflowEngine(workflow_model(await work_item_workflow(session, item)))
    previous, ended = item.state, engine.stopped_state()
    common = {"project_id": project.id, "work_item_id": item.id, "project_slug": project.slug}
    if ended is not None and ended != previous:
        item.state = ended
        said = f"{why}: {reason}" if reason else why
        await persist_event(
            session,
            EventType.WORKITEM_STATE_CHANGED,
            **common,
            subject=item.tracker_key,
            **{"from": previous, "to": ended, "reason": said, "by": principal.email},
        )
    item.closed_at = utcnow()
    item.paused = False
    item.pending_migration = None
    await end_with_the_work_item(session, project, item, StateOutcome.CANCELLED.value)
    await persist_event(
        session,
        EventType.WORKITEM_CLOSED,
        **common,
        subject=item.tracker_key,
        state=item.state,
        cost_usd=float((item.totals or {}).get("cost_usd", 0.0)),
    )
    await record(
        session,
        principal,
        "workitem.stop",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        reason=reason,
        state=item.state,
        **audit,
    )


async def grant_top_up(
    session: AsyncSession, principal: Principal, project: Project, item: WorkItem, top_up_usd: float | None
) -> None:
    """ "Replay the stage" on a work item whose budget is spent needs a stated top-up (S27-04, ADR
    0047): the click no longer re-opens money nobody granted. A top-up adds to the ticket budget and
    is recorded in the audit log, with who granted it."""
    from . import policy_engine
    from .budgets import DEFAULT_FLOOR_USD, ticket_left

    if top_up_usd is None:
        left = await ticket_left(session, await policy_engine(session, project.id), item)
        if left < DEFAULT_FLOOR_USD:
            refusal = (
                f"the work item's budget is spent ({left:.2f} $ left): replaying the stage needs a "
                "top-up — send `top_up_usd`"
            )
            # The code is what the console reads to ask for the amount (S27-17): the sentence is for a person.
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "State conflict",
                refusal,
                errors=[{"code": BUDGET_SPENT, "msg": refusal}],
            )
        return
    item.budget_top_up_usd = round(float(item.budget_top_up_usd or 0.0) + top_up_usd, 6)
    await record(
        session,
        principal,
        "workitem.budget_top_up",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        top_up_usd=top_up_usd,
        total_top_up_usd=item.budget_top_up_usd,
    )


async def rerun_stage(
    session: AsyncSession, principal: Principal, project: Project, item: WorkItem, reason: str | None
) -> None:
    """Replay the stage the work item is in, with the rights of a principal: the same budget rule as the
    console's `rerun_stage` action (a spent budget needs a top-up, which only the console grants), the same
    signal and the same audit row. The caller checked `ITEM_CONTROL`."""
    await grant_top_up(session, principal, project, item, None)
    await supersede_parking_requests(session, item, principal.email)
    await deliver_control(
        project.slug, item.tracker_key, Control(action="rerun_stage", reason=reason, by=principal.email)
    )
    await record(
        session,
        principal,
        "workitem.rerun_stage",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        reason=reason,
    )
    await record_activity(session, project.org_id, principal.user_id)
