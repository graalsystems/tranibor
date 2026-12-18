# SPDX-License-Identifier: Apache-2.0
"""A run's phases as the API writes and serves them (ADR 0326, `tranibor_core.run_phases`).

The API writes one instant, `ready_at`: the run's runner calls the platform for the first time — its egress
token, or its input when it asks for no egress token — as soon as its process starts in its sandbox, on every
executor, before anything else it does. The orchestrator writes the others.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import update
from tranibor_core.domain import utcnow
from tranibor_core.run_phases import phases_of

from ..db.models import Run
from ..schemas import RunPhasesDto


async def note_ready(session: Any, run_id: str) -> None:
    """The run's runner has called: its agent or its job is starting (`ready_at`), written once.

    A conditional update, so that two first calls at once, a resumed sandbox's second runner, or a replayed
    call keep the first instant."""
    await session.execute(
        update(Run)
        .where(Run.id == run_id, Run.ready_at.is_(None))
        .values(ready_at=utcnow())
        .execution_options(synchronize_session=False)
    )


def phases_dto(run: Run) -> RunPhasesDto:
    """The four durations between the run's instants, each null when one of its two ends is unknown."""
    phases = phases_of(run.started_at, run.admitted_at, run.ready_at, run.ended_at, run.settled_at)
    return RunPhasesDto(**phases.as_dict())


__all__ = ["note_ready", "phases_dto"]
