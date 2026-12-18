# SPDX-License-Identifier: Apache-2.0
"""Where the orchestrator writes a run's admission (ADR 0326, `tranibor_core.run_phases`).

The orchestrator writes `queued_at` (the row's `started_at`) when the stage prepares the run, `admitted_at`
here: at the run's start for an executor without a queue, else at the first status answer that says the run
left the queue (`note_admission`), and `settled_at` when its outcome is applied to its work item
(`interpretation.settle_finished_runs`). The API writes `ready_at`, at the runner's first call
(`tranibor_api.services.run_phases`). Each is written once: a replayed activity, a resumed sandbox or a later
poll keeps the first instant.

The run is read as any object with `admitted_at` and `started_at`: this module names no model of the API's
(ADR 0099).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from tranibor_core import utcnow
from tranibor_core.domain import ExecStatus
from tranibor_core.run_phases import admission_of

#: An executor that can hold a run without a slot (`max_active`) says so with this capability.
QUEUE = "queue"


def admitted_at_start(run: Any, capabilities: Any) -> None:
    """An executor without a queue admits a run when it starts it: its `admitted_at` is its `queued_at`."""
    if run.admitted_at is None and QUEUE not in set(capabilities or ()):
        run.admitted_at = run.started_at or utcnow()


def note_admission(run: Any, status: ExecStatus, now: datetime | None = None) -> bool:
    """Writes the run's admission from one status answer of its executor, once; whether it wrote it."""
    if run is None or run.admitted_at is not None:
        return False
    admitted = admission_of(status, now or utcnow())
    if admitted is None:
        return False
    run.admitted_at = admitted
    return True


__all__ = ["QUEUE", "admitted_at_start", "note_admission"]
