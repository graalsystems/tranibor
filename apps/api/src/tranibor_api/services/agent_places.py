# SPDX-License-Identifier: Apache-2.0
"""How many agents of an organisation are at work: what its limit is counted against (ADR 0379).

A place is held by an agent's run from the moment it is prepared (its budget reserved, its key about to be
minted) until it ends. It is held by neither:

- a run that waits for a place (`place_asked_at`): counting it would make the wait fill the limit;
- a `job` step, which holds a job's slot, never an agent's (ADR 0332), nor a `decision` step, one call to a
  model with no sandbox (ADR 0121);
- a run whose sandbox sleeps while a person answers: its row is closed by the result that asked the question
  (ADR 0143), and its executor gives its slot back (#3298). Resumed, it is at work again at once, over the
  limit if need be, as it is over the executor's cap;
- a run on its work owner's own machine (ADR 0262), which takes no slot of the platform.

Read by the orchestrator, which admits, and by whoever shows the figure: one definition of "at work".
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.placement import PLATFORM
from tranibor_core.run_closure import OPEN_RUN_STATUSES

from ..db.models import Project, Run

#: `runs.backend` of the steps that take no agent's place: a job, a decision.
WITHOUT_A_PLACE = ("job", "decision")


def holds_a_place() -> ColumnElement[bool]:
    """The runs that hold a place now, whatever their organisation."""
    return and_(
        Run.status.in_(sorted(OPEN_RUN_STATUSES)),
        Run.ended_at.is_(None),
        Run.imported.is_(False),
        Run.place_asked_at.is_(None),
        or_(Run.backend.is_(None), Run.backend.not_in(WITHOUT_A_PLACE)),
        or_(Run.executed_at.is_(None), Run.executed_at == PLATFORM),
    )


def waits_for_a_place() -> ColumnElement[bool]:
    """The runs that wait for a place under their organisation's limit."""
    return and_(Run.status == "queued", Run.ended_at.is_(None), Run.place_asked_at.is_not(None))


async def agents_at_work(session: AsyncSession, org_id: str, *, but: str | None = None) -> int:
    """How many agents of the organisation are at work, every project together; `but` leaves one run out."""
    query: Any = (
        select(func.count(Run.id))
        .join(Project, Project.id == Run.project_id)
        .where(Project.org_id == org_id, holds_a_place())
    )
    if but is not None:
        query = query.where(Run.id != but)
    return int((await session.execute(query)).scalar_one())


__all__ = ["WITHOUT_A_PLACE", "agents_at_work", "holds_a_place", "waits_for_a_place"]
