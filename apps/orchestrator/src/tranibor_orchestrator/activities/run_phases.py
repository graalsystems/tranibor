# SPDX-License-Identifier: Apache-2.0
"""Where the orchestrator writes a run's phases (ADR 0320, `tranibor_core.run_phases`).

- `queued_at` (the row's `started_at`) when the stage prepares the run; - `admitted_at` when its executor
gives it a slot: at its start for an executor without a queue, else at the first status answer that says the
run left the queue (`note_admission`); - `ready_at` is written by the API, at the runner's first call
(`tranibor_api.services.run_phases`); - `settled_at` when its outcome is applied to its work item: the state
it moved it to (`mirror_state`), the next run of the work item that took its place (a retry), or the
interpreter's failure recorded (`settle_finished_runs`).

Each is written once: a replayed activity, a resumed sandbox or a later poll keeps the first instant.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import update
from tranibor_api.db.models import Run
from tranibor_core import utcnow
from tranibor_core.domain import ExecStatus
from tranibor_core.run_phases import admission_of

#: A run in one of these states is over: awaiting it again only reads its old result back.
FINISHED_RUNS = frozenset({"succeeded", "failed", "cancelled", "timed_out"})
#: An executor that can hold a run without a slot (`max_active`) says so with this capability.
QUEUE = "queue"


def admitted_at_start(run: Run, capabilities: Any) -> None:
    """An executor without a queue admits a run when it starts it: its `admitted_at` is its `queued_at`."""
    if run.admitted_at is None and QUEUE not in set(capabilities or ()):
        run.admitted_at = run.started_at or utcnow()


def note_admission(run: Run | None, status: ExecStatus, now: datetime | None = None) -> bool:
    """Writes the run's admission from one status answer of its executor, once; whether it wrote it."""
    if run is None or run.admitted_at is not None:
        return False
    admitted = admission_of(status, now or utcnow())
    if admitted is None:
        return False
    run.admitted_at = admitted
    return True


async def settle_finished_runs(session: Any, work_item_id: str, *, but: str | None = None) -> None:
    """Marks the work item's runs that are over and not settled yet as settled now: their outcome was applied.

    `but` leaves out the run being prepared (a replayed preparation finds it again). Idempotent: a settled run
    keeps its instant."""
    query = update(Run).where(
        Run.work_item_id == work_item_id,
        Run.status.in_(FINISHED_RUNS),
        Run.settled_at.is_(None),
    )
    if but is not None:
        query = query.where(Run.id != but)
    await session.execute(query.values(settled_at=utcnow()).execution_options(synchronize_session=False))


__all__ = [
    "FINISHED_RUNS",
    "QUEUE",
    "admitted_at_start",
    "note_admission",
    "settle_finished_runs",
]
