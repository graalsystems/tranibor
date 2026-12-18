# SPDX-License-Identifier: Apache-2.0
"""A step's previous run on its work item, for the stage input of its next one (ADR 0322 §2).

A review that asked for changes, run again after them, started from zero: it did not know what it had
asked nor what changed since. `prepare_stage` now hands a step the last run of the same step that ended
with a result — the same transition, or the same actor on another one (a reviewer that also reviews from
another state) — with that run's outputs, and the head of the work branch it left
(`delivery.previous_run_head`), the commit it judged. Only a run of the current pass counts (C1): a work
item that came back starts its steps afresh.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select
from tranibor_api.db.models import Run
from tranibor_contracts import PreviousRun
from tranibor_contracts.delivery import StageDelivery
from tranibor_contracts.stage import PREVIOUS_OUTPUT_MAX_CHARS

#: The reports of a run's result that name the commit it judged, most precise first: the head once it
#: committed (ADR 0322), else the commit it started from (S22-11), for a runner older than ADR 0322.
HEAD_REPORTS = ("end_commit", "start_commit")
#: How many finished runs of the step are read to find the last one that ended with a result.
_LOOKED_AT = 10


async def previous_run(
    session: Any, item: Any, *, run_id: str, transition_id: str, actor: str | None
) -> tuple[PreviousRun | None, str | None]:
    """The step's previous run with a `done` result, and the commit it left; `(None, None)` on its first."""
    same_step = Run.transition_id == transition_id
    query = select(Run).where(
        Run.work_item_id == item.id,
        Run.id != run_id,
        Run.ended_at.is_not(None),
        Run.result.is_not(None),
        or_(same_step, Run.actor == actor) if actor else same_step,
    )
    if getattr(item, "recurred_at", None) is not None:
        query = query.where(Run.created_at >= item.recurred_at)
    query = query.order_by(Run.ended_at.desc(), Run.id.desc()).limit(_LOOKED_AT)
    rows = (await session.execute(query)).scalars()
    run = next((row for row in rows if _done(row.result)), None)
    if run is None:
        return None, None
    result: dict[str, Any] = run.result or {}
    outputs = result.get("outputs")
    previous = PreviousRun(
        run_id=run.id,
        attempt=max(int(run.attempt or 1), 1),
        transition=run.transition_id or transition_id,
        ended_at=run.ended_at.isoformat(timespec="seconds") if run.ended_at else None,
        outputs={
            name: _cut(value)
            for name, value in (outputs.items() if isinstance(outputs, dict) else ())
            if value is not None
        },
    )
    return previous, _head_of(result)


async def with_previous_run(
    session: Any, item: Any, run_id: str, plan: Any, delivery: StageDelivery | None
) -> tuple[PreviousRun | None, StageDelivery | None]:
    """The stage input's `previous_run`, and its `delivery` section with the commit that run left."""
    earlier, head = await previous_run(
        session, item, run_id=run_id, transition_id=plan.transition_id, actor=plan.actor
    )
    if delivery is not None and head is not None:
        delivery = delivery.model_copy(update={"previous_run_head": head})
    return earlier, delivery


def _done(result: Any) -> bool:
    """A result that ended `done`: the run judged or did what it was for."""
    return isinstance(result, dict) and result.get("status") == "done"


def _head_of(result: dict[str, Any]) -> str | None:
    """The commit a run's result says it judged, if its runner reported one."""
    artifacts = result.get("artifacts")
    reports = artifacts.get("reports") if isinstance(artifacts, dict) else None
    if not isinstance(reports, dict):
        return None
    return next((str(reports[name]) for name in HEAD_REPORTS if reports.get(name)), None)


def _cut(value: Any) -> Any:
    """A text output cut at `PREVIOUS_OUTPUT_MAX_CHARS`; any other value as it is."""
    if isinstance(value, str) and len(value) > PREVIOUS_OUTPUT_MAX_CHARS:
        return value[:PREVIOUS_OUTPUT_MAX_CHARS] + "\n[... cut]"
    return value


__all__ = ["HEAD_REPORTS", "previous_run", "with_previous_run"]
