# SPDX-License-Identifier: Apache-2.0
"""A run's phases (ADR 0326): the wait for a slot, the start, the work, and the settling of its outcome.

A run records five instants:

- `queued_at`: the run was created (its row's `started_at`, kept under that name for compatibility);
- `admitted_at`: the executor gave it a slot — its claim or its Job was created, or its suspended Job woken;
  an executor with no queue admits a run at once, so `admitted_at` is `queued_at`;
- `ready_at`: the run's runner called the platform for the first time (its egress token or its input): the
  agent or the job is starting in its sandbox;
- `ended_at`: the run ended (its result, or the executor's end);
- `settled_at`: its outcome was applied to its work item — the state it moved it to, or the next attempt that
  took its place, or the interpreter's failure recorded.

Four durations follow, each between two instants and unknown (`None`) when either is: `waited_s` (a slot),
`start_s` (pod, image, assignment), `work_s` (the agent's or the job's own time), `settle_s` (the
interpreter's time after the run). They are read apart because they have different causes and different
remedies: a run that "took" 15 minutes for five model calls had waited for one of three slots behind fourteen
others.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from .domain import ExecStatus, aware

#: The states in which an executor has the run out of its queue: running, or over.
_OUT_OF_THE_QUEUE = frozenset({"running", "succeeded", "failed", "cancelled"})


@dataclass(frozen=True, slots=True)
class RunPhases:
    """The four durations of a run, in seconds; `None` for a phase whose two ends are not both known."""

    waited_s: float | None = None
    start_s: float | None = None
    work_s: float | None = None
    settle_s: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _seconds(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return round(max(0.0, (end - start).total_seconds()), 3)


def phases_of(
    queued_at: datetime | None,
    admitted_at: datetime | None,
    ready_at: datetime | None,
    ended_at: datetime | None,
    settled_at: datetime | None,
) -> RunPhases:
    """The durations between a run's instants.

    The instants come from different clocks (the executor's API server for an admission, the platform for the
    rest) and from polls a few seconds apart: an admission read after the runner had already called is moved
    back to that call, and none is earlier than the run's creation. No duration is negative.
    """
    queued, admitted, ready = aware(queued_at), aware(admitted_at), aware(ready_at)
    ended, settled = aware(ended_at), aware(settled_at)
    if admitted is not None and ready is not None:
        admitted = min(admitted, ready)
    if admitted is not None and queued is not None:
        admitted = max(admitted, queued)
    return RunPhases(
        waited_s=_seconds(queued, admitted),
        start_s=_seconds(admitted, ready),
        work_s=_seconds(ready, ended),
        settle_s=_seconds(ended, settled),
    )


def admission_of(status: ExecStatus, now: datetime) -> datetime | None:
    """When the executor admitted the run, read from one of its status answers; `None` while it is queued.

    The executor's own instant first (`ExecStatus.admitted_at`); else a run out of the queue was admitted when
    it started, or now; a `pending` run with nothing said is admitted (a claim not bound yet, a Job whose pod
    is not scheduled yet), a `pending` run that says why it waits is not (`waiting for a slot`), nor an
    `unknown`.
    """
    if status.admitted_at is not None:
        return status.admitted_at
    if status.state in _OUT_OF_THE_QUEUE:
        return status.started_at or now
    if status.state == "pending" and not status.message:
        return now
    return None


__all__ = ["RunPhases", "admission_of", "phases_of"]
