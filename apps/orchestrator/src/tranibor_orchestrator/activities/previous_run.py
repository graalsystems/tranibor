# SPDX-License-Identifier: Apache-2.0
"""A step's previous run on its work item, for the stage input of its next one (ADR 0329 §2).

A review that asked for changes, run again after them, started from zero: it did not know what it had
asked nor what changed since. `prepare_stage` now hands a step the last run of the same step that ended
with a result — the same transition, or the same actor on another one (a reviewer that also reviews from
another state) — with that run's outputs, and the head of the work branch it left
(`delivery.previous_run_head`), the commit it judged. Only a run of the current pass counts (C1): a work
item that came back starts its steps afresh. `stage` hands in the `Run` model, so this module imports
nothing of the API.

An actor that declares `fresh_context: true` is handed no former conclusion (ADR TRANIBOR-18): no outputs and
no head, only the verdicts of a guarantee that refused its last run. Any other step is told which of its
declared inputs changed since that run, from the digests `prepare_stage` stores with each run's input.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy import or_, select
from tranibor_contracts import PreviousRun
from tranibor_contracts.delivery import StageDelivery
from tranibor_contracts.stage import PREVIOUS_OUTPUT_MAX_CHARS

#: The reports of a run's result that name the commit it judged, most precise first: the head once it
#: committed (ADR 0329), else the commit it started from (S22-11), for a runner older than ADR 0329.
HEAD_REPORTS = ("end_commit", "start_commit")
#: How many finished runs of the step are read to find the last one that ended with a result.
LOOKED_AT = 10
#: The digest of a declared input the work item holds no document for.
ABSENT_DIGEST = "absent"
#: The key of the stored `Run.stage_input` that holds the digests (never sent to a runner).
DIGESTS_KEY = "input_digests"


def input_digests(held: Iterable[str], documents: Mapping[str, Any]) -> dict[str, str]:
    """The SHA-256 of each input a step reads, by name, in the order it declares them (ADR TRANIBOR-18)."""
    return {name: _digest(documents[name]) if name in documents else ABSENT_DIGEST for name in held}


def _digest(document: Any) -> str:
    text = json.dumps(document, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _changed_since(run: Any, digests: Mapping[str, str]) -> list[str]:
    """The current inputs whose digest differs from the run's, or that it did not hold; none when that run
    recorded no digests (recorded before ADR TRANIBOR-18, or malformed): no claim is made."""
    stored = run.stage_input.get(DIGESTS_KEY) if isinstance(run.stage_input, dict) else None
    if not isinstance(stored, dict):
        return []
    return [name for name, digest in digests.items() if stored.get(name) != digest]


def previous_run_from(
    runs: Iterable[Any],
    transition_id: str,
    *,
    fresh: bool = False,
    digests: Mapping[str, str] | None = None,
) -> tuple[PreviousRun | None, str | None]:
    """The first of `runs` (the step's finished runs, latest first) whose result ended `done`, as a stage
    input's `previous_run`, and the commit it left; `(None, None)` when none did: the step's first run.

    A `fresh` step gets neither the outputs nor the commit (ADR TRANIBOR-18); any other gets `changed_inputs`,
    the declared inputs whose `digests` differ from that run's."""
    run = next((row for row in runs if _done(row.result)), None)
    if run is None:
        return None, None
    result: dict[str, Any] = run.result or {}
    outputs = None if fresh else result.get("outputs")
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
        changed_inputs=[] if fresh or digests is None else _changed_since(run, digests),
    )
    return previous, None if fresh else _head_of(result)


def with_head(delivery: StageDelivery | None, head: str | None) -> StageDelivery | None:
    """The stage input's `delivery` section with the commit the step's previous run left, if both exist."""
    if delivery is None or head is None:
        return delivery
    return delivery.model_copy(update={"previous_run_head": head})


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


__all__ = ["DIGESTS_KEY", "HEAD_REPORTS", "LOOKED_AT", "input_digests", "previous_run_from", "with_head"]


async def with_previous_run(
    session: Any,
    run_model: Any,
    item: Any,
    run_id: str,
    plan: Any,
    delivery: Any,
    digests: Mapping[str, str] | None = None,
) -> tuple[PreviousRun | None, Any]:
    """The step's previous run on the work item: the last run of the current pass (C1) on the same
    transition, or by the same actor on another one, that ended with a `done` result; and the `delivery`
    section with the commit it judged. `run_model` is the API's `Run` table. A step whose actor declares
    `fresh_context` keeps only the verdicts of a guarantee that refused that run (ADR TRANIBOR-18); `digests`
    are the current digests of the step's inputs."""
    fresh = bool(getattr(plan, "fresh_context", False))
    run = run_model
    same_step = run.transition_id == plan.transition_id
    query = select(run).where(
        run.work_item_id == item.id,
        run.id != run_id,
        run.ended_at.is_not(None),
        run.result.is_not(None),
        or_(same_step, run.actor == plan.actor) if plan.actor else same_step,
    )
    if getattr(item, "recurred_at", None) is not None:
        query = query.where(run.created_at >= item.recurred_at)
    query = query.order_by(run.ended_at.desc(), run.id.desc()).limit(LOOKED_AT)
    earlier, head = previous_run_from(
        (await session.execute(query)).scalars(), plan.transition_id, fresh=fresh, digests=digests
    )
    if earlier is not None:
        # A step refused by a guarantee after it ended `done` runs again with the refusal (#3252).
        from .gates import gate_failures_of

        failures = await gate_failures_of(session, earlier.run_id)
        if fresh and not failures:
            return None, delivery
        earlier = earlier.model_copy(update={"gate_failures": failures})
    return earlier, with_head(delivery, head)
