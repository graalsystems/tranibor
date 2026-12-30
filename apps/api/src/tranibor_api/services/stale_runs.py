# SPDX-License-Identifier: Apache-2.0
"""A space's runs are never left open (ADR 0348 §9, S105-08): the sweep of stale work items.

An open work item of a space whose interpreter has **not moved for 24 hours** is stopped with the reason
`stale`, through the path a person's stop takes (`work_item_controls.stop_for_the_platform`: never started,
it closes here; a live interpreter is signalled and its run in flight stopped; an ended one leaves it to
close here), and its owner is told once, in person (`personal_notices`, ADR 0246).

**Not moved** is read in the database, where every move of an interpreter leaves a trace, and never asked of
Temporal (an interpreter that hangs is as stale as one that died, and the stop path handles both):

- the work item itself was not written for 24 hours (`work_items.updated_at`: a state, a total, a document,
  a pause), and it was born more than 24 hours ago;
- no event of it is younger (`events.ts`: every state change, step, decision and run writes one);
- no run of it was created or written since (`runs.created_at`, `runs.updated_at`: a run queued, admitted,
  running or ended).

**Not stale**, whatever its age: a work item that waits for a person (an undecided request of a step, a batch
of writes waiting for its owner's confirmation, which expires on its own after 7 days, ADR 0334 §4), for the
date an approved action leaves at (ADR 0398), or that
its owner paused. They wait on purpose, and the owner sees them in their own work.

The task loop calls `sweep_when_due` each minute; it sweeps at most once per `EVERY` per replica and at most
`BATCH` work items per pass, the stalest first. It is idempotent: a stopped item is closed (or its interpreter
asked to close it), and the notice of a work item, which is written in the same transaction as its stop, keeps
a second pass or a second replica from stopping it again.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.restricted import is_marked

from ..db.models import Action, Event, HumanRequest, PersonalNotice, Project, Run, WorkItem, WriteBatch
from ..logging import get_logger
from ..rbac import SYSTEM
from . import personal_notices
from .spaces import owner_of, spaces_only
from .work_item_controls import stop_for_the_platform
from .write_batches import WAITING

log = get_logger("tranibor.stale_runs")

#: How long an interpreter may stay still before its work item is stopped.
STALE_AFTER: Final = timedelta(hours=24)
#: The reason the stop carries: on the timeline, in the audit row, to the interpreter.
STALE: Final = "stale"
#: How often a replica sweeps: the task loop runs each minute, the sweep at most this often.
EVERY: Final = timedelta(minutes=10)
#: The most work items one pass stops: what is left waits for the next pass.
BATCH: Final = 20

_last_sweep: datetime | None = None


def _still(cutoff: datetime) -> list[object]:
    """The conditions of a work item of a space that has not moved since `cutoff` and waits for nobody."""
    return [
        spaces_only(),
        WorkItem.closed_at.is_(None),
        WorkItem.paused.is_(False),
        WorkItem.created_by.is_distinct_from("eval"),
        WorkItem.created_at <= cutoff,
        WorkItem.updated_at <= cutoff,
        ~exists().where(Event.work_item_id == WorkItem.id, Event.ts > cutoff),
        ~exists().where(
            Run.work_item_id == WorkItem.id, or_(Run.created_at > cutoff, Run.updated_at > cutoff)
        ),
        ~exists().where(HumanRequest.work_item_id == WorkItem.id, HumanRequest.decided_at.is_(None)),
        # Approved for a date that has not come (ADR 0398): nothing moves until then, on purpose.
        ~exists().where(
            Action.work_item_id == WorkItem.id, Action.status == "approved", Action.send_at.is_not(None)
        ),
        ~exists().where(WriteBatch.work_item_id == WorkItem.id, WriteBatch.state == WAITING),
        # Told once: a pass that already stopped it (its interpreter may take a moment to close it).
        ~exists().where(
            and_(
                PersonalNotice.kind == personal_notices.RUN_STALE,
                PersonalNotice.reference == WorkItem.id,
            )
        ),
    ]


async def stale_items(
    session: AsyncSession, *, now: datetime | None = None, limit: int = BATCH
) -> list[tuple[WorkItem, Project]]:
    """The open work items of spaces whose interpreter has not moved for `STALE_AFTER`, stalest first."""
    cutoff = (now or utcnow()) - STALE_AFTER
    rows = await session.execute(
        select(WorkItem, Project)
        .join(Project, Project.id == WorkItem.project_id)
        .where(*_still(cutoff))  # type: ignore[arg-type]
        .order_by(WorkItem.updated_at, WorkItem.id)
        .limit(limit)
    )
    return [(item, project) for item, project in rows.tuples().all()]


async def _tell_the_owner(session: AsyncSession, project: Project, item: WorkItem) -> None:
    from ..tenant_host import org_base_url_of_id

    owner = owner_of(project)
    if owner is None:  # pragma: no cover - a space always has its owner
        return
    base = await org_base_url_of_id(session, project.org_id)
    await personal_notices.queue(
        session,
        org_id=project.org_id,
        user_id=owner,
        kind=personal_notices.RUN_STALE,
        reference=item.id,
        payload=personal_notices.stale_run_of(
            url=f"{base}/p/{project.slug}/items/{item.id}",
            tracker_key=item.tracker_key,
            hours=int(STALE_AFTER.total_seconds() // 3600),
            marked=is_marked(item),
        ),
    )


async def sweep(session: AsyncSession, *, now: datetime | None = None, limit: int = BATCH) -> list[str]:
    """Stop the stale work items of spaces, at most `limit`, and tell each owner; the ids stopped. One that
    cannot be stopped is logged and left to the next pass: it does not stop the others."""
    stopped: list[str] = []
    for item, project in await stale_items(session, now=now, limit=limit):
        try:
            async with session.begin_nested():
                await stop_for_the_platform(session, SYSTEM, project, item, STALE)
                await _tell_the_owner(session, project, item)
            stopped.append(item.id)
        except Exception as error:
            log.warning("stale_run.stop_failed", work_item=item.id, error=str(error)[:300])
    if stopped:
        log.info("stale runs of spaces stopped", items=stopped)
    return stopped


async def sweep_when_due(*, now: datetime | None = None) -> list[str]:
    """The task loop's call: a sweep at most once per `EVERY` in this replica, in a session of its own."""
    from ..db.session import ALL_ORGS, session_scope

    global _last_sweep  # noqa: PLW0603 - the replica's own clock of its last sweep
    moment = now or utcnow()
    if _last_sweep is not None and moment - _last_sweep < EVERY:
        return []
    _last_sweep = moment
    async with session_scope(orgs=ALL_ORGS) as session:
        return await sweep(session, now=moment)


def forget_the_last_sweep() -> None:
    """For a test: the next `sweep_when_due` sweeps."""
    global _last_sweep  # noqa: PLW0603
    _last_sweep = None
