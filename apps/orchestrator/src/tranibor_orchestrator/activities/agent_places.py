# SPDX-License-Identifier: Apache-2.0
"""A run beyond its organisation's limit of agents at work waits, and starts when a place frees up (ADR 0379).

The limit is an extension's (`tranibor_core.admission.declare_concurrency_limit`); the count, the order and
the lock are here. `prepare_stage` looks twice. First before it reserves anything: with no place, the stage is
not prepared at all, the run's row says it waits and why, and the workflow asks again (`ask_for_a_place`)
until there is one, then prepares the stage from the start. Then once more under the organisation's lock, as
the last thing before the run's row is written and committed: two runs that both saw the last place take it
one after the other, and the second one waits instead (its whole transaction is rolled back, its reservation
included).

Who goes first is ADR 0332's order: the class of the work item (further along, other, finding), then the time
the run was queued. A run that did not ask for `STOPPED_ASKING` is passed over: its interpreter died, and the
first in line must be one that can take the place.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from temporalio import activity
from temporalio.exceptions import ApplicationError, ApplicationErrorCategory
from tranibor_api.db.models import Organization, Project, Run
from tranibor_api.services import admission_facts, agent_places, budgets, persist_event
from tranibor_contracts import EventType
from tranibor_core import utcnow
from tranibor_core.admission import concurrency_limit
from tranibor_core.admission_order import admission_rank
from tranibor_core.domain import aware
from tranibor_core.placement import PLATFORM, Placement
from tranibor_core.run_closure import run_is_closed

from .base import db, load_work_item, project_bundle, without_secrets
from .interpretation import settle_finished_runs
from .plan import StagePlan
from .stage_tools import agent_of_run

logger = structlog.get_logger("tranibor.agent_places")

#: The type of the error `ask_for_a_place` ends with when there is none yet: Temporal retries it, which is the
#: wait. No worker's slot and no line of the workflow's history is spent between two tries.
NO_PLACE_YET = "no_place_yet"
#: How long after a try the next one comes: the first runs of the line often, the others less.
ASKS_AGAIN = timedelta(seconds=15)
FAR_IN_LINE_ASKS_AGAIN = timedelta(seconds=60)
FAR_IN_LINE = 5
#: A waiting run that did not ask for this long is passed over: well above the longest pause between tries.
STOPPED_ASKING = timedelta(minutes=10)


@dataclass(frozen=True)
class Line:
    """Where a run stands for a place: the limit, the agents at work, the waiting runs ranked before it."""

    limit: int
    at_work: int
    ahead: int

    @property
    def has_a_place(self) -> bool:
        return self.ahead < self.limit - self.at_work

    def why(self) -> str:
        """What the waiting run says (`queued_reason`)."""
        if self.limit == 0:
            return (
                "waiting for a place in its organisation (its limit of agents at work is 0: none starts "
                "until it is raised)"
            )
        before = f"; {self.ahead} queued before it" if self.ahead else ""
        return (
            f"waiting for a place in its organisation ({self.at_work} of {self.limit} agents at work{before})"
        )

    def asks_again_in(self) -> timedelta:
        return ASKS_AGAIN if self.ahead < FAR_IN_LINE else FAR_IN_LINE_ASKS_AGAIN


@dataclass
class NoPlaceYet(Exception):  # noqa: N818 - "not yet" says what it is: neither an error nor a refusal
    """Raised in `prepare_stage`'s transaction, which rolls back: nothing of the stage stays prepared. `shown`
    is what the waiting run's row says of it meanwhile (its backend, its model, its agent)."""

    line: Line
    shown: dict[str, Any]


async def _line_of(
    session: Any, org_id: str, limit: int, *, run_id: str, work_item_id: str, queued_at: datetime | None
) -> Line:
    """`queued_at` None: a run that waits for the first time, last of its class."""
    now = utcnow()
    waiting = (
        await session.execute(
            select(Run.id, Run.work_item_id, Run.started_at)
            .join(Project, Project.id == Run.project_id)
            .where(
                Project.org_id == org_id,
                agent_places.waits_for_a_place(),
                Run.place_asked_at > now - STOPPED_ASKING,
                Run.id != run_id,
            )
        )
    ).all()
    classes = await admission_facts.admission_classes(
        session, [work_item_id, *(str(item) for _, item, _ in waiting)]
    )

    def rank(run: str, item: str, since: datetime | None) -> tuple[int, datetime, str]:
        return admission_rank(classes.get(item)), aware(since) or datetime.max.replace(tzinfo=UTC), run

    mine = rank(run_id, work_item_id, queued_at)
    return Line(
        limit=limit,
        at_work=await agent_places.agents_at_work(session, org_id, but=run_id),
        ahead=sum(1 for run, item, since in waiting if rank(str(run), str(item), since) < mine),
    )


@dataclass(frozen=True)
class PlaceAsked:
    """The place a run asks for while its stage is prepared. `limit` None: it needs none, because no extension
    declares a limit for its organisation, or because the run goes to its work owner's own machine, which
    takes no slot of the platform (ADR 0262)."""

    session: Any
    org_id: str
    limit: int | None
    run_id: str
    work_item_id: str
    queued_at: datetime | None
    shown: dict[str, Any]

    async def look(self) -> None:
        """Raises `NoPlaceYet` when there is none, by a plain read: another run may take what it sees before
        this one commits."""
        if self.limit is None:
            return
        line = await _line_of(
            self.session,
            self.org_id,
            self.limit,
            run_id=self.run_id,
            work_item_id=self.work_item_id,
            queued_at=self.queued_at,
        )
        if not line.has_a_place:
            raise NoPlaceYet(line, self.shown)

    async def take(self) -> None:
        """The same, under the organisation's lock, held from here to the end of the transaction, which writes
        the run's row: the next run counts it. Called last, so that the lock is held for the time of a few
        writes, never for the preparation of a stage."""
        if self.limit is None:
            return
        await budgets.lock_budget_scopes(self.session, [f"agents:{self.org_id}"])
        await self.look()


async def place_or_wait(
    session: Any,
    bundle: Any,
    item: Any,
    run_id: str,
    existing: Run | None,
    placement: Placement,
    shown: dict[str, Any],
    admit: Callable[[], Awaitable[None]],
) -> PlaceAsked:
    """The first look, before anything is reserved: the place to `take` once the stage is prepared, or
    `NoPlaceYet`. `admit` is asked before the run is sent to wait: what an extension refuses is refused now,
    not after the wait."""
    place = PlaceAsked(
        session=session,
        org_id=bundle.project.org_id,
        limit=await concurrency_limit(bundle.org_slug) if placement.executed_at == PLATFORM else None,
        run_id=run_id,
        work_item_id=item.id,
        queued_at=existing.started_at if existing is not None and existing.place_asked_at else None,
        shown=shown,
    )
    try:
        await place.look()
    except NoPlaceYet:
        await admit()
        raise
    return place


def shown_of(plan: StagePlan, agent: Any, backend: str, resolved: Any) -> dict[str, Any]:
    """What the run's row says of what will run, prepared or waiting for its place."""
    slug, version, trial_spec = agent_of_run(agent, plan.trial_spec)
    model, effort = (
        (resolved.litellm_model, resolved.effort.applied)
        if resolved is not None
        else (f"a2a:{agent.agent.slug}", None)
    )
    return {
        "backend": backend,
        "model": model,
        "effort": effort,
        "agent_slug": slug,
        "agent_version": version,
        "trial_spec": trial_spec,
    }


def answered_before(existing: Run | None, run_id: str) -> dict[str, Any] | None:
    """What a preparation played before answers again: the stage input it wrote, or `ended` for a run that
    was stopped while it waited for its place (ADR 0379)."""
    if existing is not None and existing.stage_input:
        # No secret in a Temporal payload (#519): `start_run` mints the run token itself.
        stage_input = without_secrets(existing.stage_input, keep_gateway_key=False)
        return {"run_id": run_id, "stage_input": stage_input, "reused": True}
    return {"run_id": run_id, "ended": True} if ended_while_waiting(existing) else None


def named(run: Run, plan: StagePlan, shown: dict[str, Any]) -> None:
    """What the run's row says of what will run, prepared or waiting: its step, its attempt, `shown_of`."""
    run.transition_id, run.stage_role = plan.transition_id, plan.role
    run.attempt, run.actor = plan.attempt, plan.actor
    for name, value in shown.items():
        setattr(run, name, value)


def queued_since(existing: Run | None) -> datetime:
    """The run's `queued_at` once it is prepared: when it began to wait, or now."""
    waited = existing.started_at if existing is not None and existing.place_asked_at is not None else None
    return waited or utcnow()


def ended_while_waiting(run: Run | None) -> bool:
    """A person stopped the run while it waited, or its interpreter died: nothing prepares it again."""
    return run is not None and run.place_asked_at is not None and run_is_closed(run)


async def wait_in_line(plan: StagePlan, run_id: str, full: NoPlaceYet) -> dict[str, Any]:
    """The run's row, queued with its reason, and what the workflow is told: `waiting`. No key, no
    reservation, no stage input. Replayable: the row is found by its id and keeps when it was first queued."""
    async with db() as session:
        bundle = await project_bundle(session, plan.project_id)
        item = await load_work_item(session, plan.work_item_id)
        existing = await session.get(Run, run_id)
        if ended_while_waiting(existing):
            return {"run_id": run_id, "ended": True}
        first = existing is None or existing.place_asked_at is None
        run = existing or Run(id=run_id, work_item_id=item.id, project_id=bundle.project.id)
        named(run, plan, full.shown)
        run.status = "queued"
        run.queued_reason = full.line.why()
        if first:
            run.started_at = utcnow()
        run.place_asked_at = utcnow()
        if existing is None:
            session.add(run)
        # It takes the place of the work item's runs that are over, as a prepared run does (ADR 0326).
        await settle_finished_runs(session, item.id, but=run_id)
        if first:
            await persist_event(
                session,
                EventType.RUN_QUEUED,
                project_id=bundle.project.id,
                work_item_id=item.id,
                project_slug=bundle.slug,
                subject=run_id,
                run_id=run_id,
                stage=plan.role,
                reason=run.queued_reason,
            )
        logger.info("run waits for its organisation's limit", run_id=run_id, reason=run.queued_reason)
        return {"run_id": run_id, "waiting": run.queued_reason}


async def forget_the_refused(run_id: str) -> None:
    """The stage of a run that waited was refused once its turn came (its organisation is suspended, no budget
    is left, its agent was revoked). A refused stage has no run, and this one gets none either: the row that
    waited goes, or it would say "queued" forever and count as an attempt. The journal keeps that it was
    queued, the work item why it was refused. A run that never waited has no row here."""
    async with db() as session:
        run = await session.get(Run, run_id)
        if run is not None and run.place_asked_at is not None and not run_is_closed(run):
            await session.delete(run)


@activity.defn(name="ask_for_a_place")
async def ask_for_a_place(payload: dict[str, Any]) -> dict[str, Any]:
    """One look at the line for a waiting run: `{"place": True}` when its stage can be prepared, `{"ended":
    True}` when it was stopped meanwhile. Otherwise it fails with `NO_PLACE_YET`, and Temporal's retry is the
    wait: the limit is read again at each try, so raising, lowering or removing it counts at the next one.

    It takes nothing: `prepare_stage` does, under the lock. Replayable: it only says when it last asked."""
    run_id = str(payload["run_id"])
    async with db() as session:
        run = await session.get(Run, run_id)
        if run is None or (run.place_asked_at is None and not run_is_closed(run)):
            return {"place": True}  # nothing waits under this name: `prepare_stage` says what there is
        if run_is_closed(run):
            return {"ended": True}
        org = (
            await session.execute(
                select(Organization)
                .join(Project, Project.org_id == Organization.id)
                .where(Project.id == run.project_id)
            )
        ).scalar_one()
        limit = await concurrency_limit(org.slug)
        run.place_asked_at = utcnow()
        if limit is None:
            return {"place": True}
        line = await _line_of(
            session, org.id, limit, run_id=run.id, work_item_id=run.work_item_id, queued_at=run.started_at
        )
        if line.has_a_place:
            return {"place": True}
        if run.queued_reason != line.why():
            run.queued_reason = line.why()
    raise ApplicationError(
        line.why(),
        type=NO_PLACE_YET,
        next_retry_delay=line.asks_again_in(),
        category=ApplicationErrorCategory.BENIGN,
    )


__all__ = [
    "NO_PLACE_YET",
    "Line",
    "NoPlaceYet",
    "PlaceAsked",
    "answered_before",
    "ask_for_a_place",
    "forget_the_refused",
    "named",
    "place_or_wait",
    "queued_since",
    "shown_of",
    "wait_in_line",
]
