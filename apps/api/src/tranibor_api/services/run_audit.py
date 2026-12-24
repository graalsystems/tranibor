# SPDX-License-Identifier: Apache-2.0
"""What a run did, kept in the audit log: one `run.finish` entry for each run that ended (ADR 0358).

A run is closed by several writers (the runner's result, the orchestrator's close and outcome, a decision, a
person's stop, a lost outpost offer), some with a bulk `UPDATE` no ORM hook sees. So the entry is written by
one pass of the API over the rows they all leave behind, once the run has settled, and not by each writer.
The pass claims the run by a conditional update of `runs.finish_audited_at` in the transaction that writes
the entry: every replica may run it, and a run is written once. `resume_run` clears the mark, so a run that
waited for a person and went on gets an entry for each time it ended.

The entry holds names, ids and figures. Never a prompt, an argument or a message. Personal use is for that
person alone: the entry of a run in a personal space holds the figures and nothing that names the person,
their space, their ticket or their own agent, and calls the run by a digest (`run_reference`).
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections import Counter
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Any

from prometheus_client import Counter as PromCounter
from sqlalchemy import ColumnElement, and_, func, or_, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_core.run_closure import CLOSED_RUN_STATUSES

from ..audit import record
from ..db.models import Action, Agent, CostLedger, Project, Run, WorkItem
from ..db.session import ALL_ORGS, session_scope
from ..logging import get_logger
from ..metrics import registry
from ..rbac import Principal
from .spaces import is_space
from .tool_call_cap import IN_FLIGHT

log = get_logger("tranibor.run_summary")

FINISH_ACTION = "run.finish"
#: A closed run is left this long: the outcome activity may still change how it ended.
SETTLE = timedelta(seconds=60)
#: And this long at most for its spend to be read from the gateway, so the entry holds its cost.
SPEND_WAIT = timedelta(minutes=15)
#: The pass records the runs that ended within this; an older run without an entry predates the pass, and the
#: retention writes it (`backfilled`) before it removes anything of the run.
RECENT = timedelta(days=7)
MAX_WRITE_NAMES = 50
#: An action whose effects went out, or may have.
WRITTEN = ("succeeded", "awaiting_evidence", "in_doubt")
#: An action's `kind` is a name (`connector.operation`); anything else is not copied into the log.
_NAME = re.compile(r"^[\w.:/-]{1,128}$")

recorded_total = PromCounter(
    "tranibor_run_summaries_total", "Run summaries written to the audit log (this process)", registry=registry
)
failures_total = PromCounter(
    "tranibor_run_summary_failures_total",
    "Runs whose audit summary raised an error (this process)",
    registry=registry,
)

Scope = Callable[..., AbstractAsyncContextManager[AsyncSession]]


def run_reference(run_id: str) -> str:
    """What the log calls a personal run: its id holds the ticket's, so only a digest of it is written.
    Whoever holds the run computes the same one."""
    return f"run:{hashlib.sha256(run_id.encode()).hexdigest()[:32]}"


def ended_at() -> ColumnElement[datetime]:
    """When a closed run ended; a row closed before closing dated it falls back on when it started."""
    return func.coalesce(Run.ended_at, Run.started_at, Run.created_at)


def unsummarised() -> tuple[ColumnElement[bool], ...]:
    return (
        Run.finish_audited_at.is_(None),
        Run.status.in_(sorted(CLOSED_RUN_STATUSES)),
        Run.imported.is_(False),  # a demonstration history: nothing ran
    )


async def summarise(session: AsyncSession, run_id: str, *, backfilled: bool = False) -> bool:
    """Write the run's entry in the caller's transaction, unless it is written or the run is open."""
    claimed = await session.execute(
        update(Run)
        .where(Run.id == run_id, *unsummarised())
        .values(finish_audited_at=utcnow(), updated_at=Run.updated_at)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:  # type: ignore[attr-defined]
        return False
    run = (
        await session.execute(select(Run).where(Run.id == run_id).execution_options(populate_existing=True))
    ).scalar_one()
    project = await session.get(Project, run.project_id)
    assert project is not None  # the foreign key
    item = await session.get(WorkItem, run.work_item_id)
    agent_id, agent_scope = None, None
    if run.agent_slug:
        found = (
            await session.execute(
                select(Agent.id, Agent.scope).where(
                    Agent.org_id == project.org_id, Agent.slug == run.agent_slug
                )
            )
        ).first()
        if found is not None:
            agent_id, agent_scope = found
    personal = is_space(project)
    # In a personal space an agent is named only when it is known to be a shared one.
    own_agent = personal and agent_scope in (None, "personal")
    # A job or a decision step is no agent's work: the platform is its actor.
    actor = None
    if run.agent_slug:
        actor_id = "personal" if own_agent else agent_id or run.agent_slug
        actor = Principal(user_id=actor_id, email="", kind="agent")
    tool_calls = (
        await session.execute(
            select(func.count()).where(
                CostLedger.run_id == run.id, CostLedger.kind == "tool", CostLedger.provider != IN_FLIGHT
            )
        )
    ).scalar_one()
    kinds = (
        await session.execute(select(Action.kind).where(Action.run_id == run.id, Action.status.in_(WRITTEN)))
    ).scalars()
    writes = sorted(Counter(k for k in kinds if _NAME.match(k)).items(), key=lambda w: (-w[1], w[0]))
    started, ended = aware(run.started_at), aware(run.ended_at)
    tokens = run.tokens or {}
    scheme, _, subject = (run.on_behalf_of or "").partition(":")
    payload: dict[str, Any] = {
        "run_id": run.id,
        "project": project.slug,
        "work_item_id": run.work_item_id,
        "work_item_key": item.tracker_key if item else None,
        "agent": run.agent_slug,
        "agent_version": run.agent_version,
        "step": run.transition_id,
        "stage": run.stage_role,
        "model": run.model,
        "acted_for": subject if scheme in ("initiator", "responsible") else None,
        "status": run.status,
        "ended_at": ended.isoformat() if ended else None,
        "duration_s": round((ended - started).total_seconds()) if started and ended else None,
        "cost_usd": round(float(run.cost_usd or 0.0), 6),
        "tokens_in": int(tokens.get("tokens_in", 0)),
        "tokens_out": int(tokens.get("tokens_out", 0)),
        "tool_calls": int(tool_calls),
        "writes": [{"operation": name, "count": count} for name, count in writes[:MAX_WRITE_NAMES]],
    }
    if len(writes) > MAX_WRITE_NAMES:
        payload["writes_left_out"] = len(writes) - MAX_WRITE_NAMES
    if resumed := int(tokens.get("resumed", 0)):
        payload["resumption"] = resumed
    if backfilled:
        payload["backfilled"] = True
    reference = run.id
    if personal:
        reference = run_reference(run.id)
        for name in ("project", "work_item_id", "work_item_key", "acted_for"):
            del payload[name]
        if own_agent and run.agent_slug:
            del payload["agent"], payload["agent_version"]
        payload |= {"run_id": reference, "personal": True}
    await record(
        session,
        actor,
        FINISH_ACTION,
        org_id=project.org_id,
        target_type="run",
        target_id=reference,
        **payload,
    )
    return True


async def summarise_pages(
    *where: ColumnElement[bool],
    backfilled: bool,
    page: int,
    limit: int | None = None,
    pause_s: float = 0.0,
    scope: Scope = session_scope,
) -> tuple[int, int]:
    """The entries of the runs of `where` that have none, the oldest first, `page` runs at a time: how many
    were written, and how many failed. Stops once `limit` are written. A cursor moves past the runs that
    fail, so that they never keep the others waiting."""
    written = failed = 0
    after: ColumnElement[bool] = true()
    while limit is None or written < limit:
        async with scope(orgs=ALL_ORGS) as session:
            found = (
                await session.execute(
                    select(Run.id, ended_at())
                    .where(*unsummarised(), *where, after)
                    .order_by(ended_at(), Run.id)
                    .limit(page)
                )
            ).all()
        done, refused = await summarise_each([run_id for run_id, _ in found], backfilled, scope)
        written, failed = written + done, failed + refused
        if len(found) < page:
            break
        last_id, last_end = found[-1]
        after = or_(ended_at() > last_end, and_(ended_at() == last_end, Run.id > last_id))
        await asyncio.sleep(pause_s)
    return written, failed


async def summarise_each(run_ids: list[str], backfilled: bool, scope: Scope) -> tuple[int, int]:
    """One transaction per run: a run that fails does not stop the others, and no transaction holds the
    heads of several organisations' audit chains. How many were written, and how many failed."""
    written = failed = 0
    for run_id in run_ids:
        try:
            async with scope(orgs=ALL_ORGS) as session:
                done = await summarise(session, run_id, backfilled=backfilled)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            failed += 1
            failures_total.inc()
            log.warning("run.summary_failed", run_id=run_id, error=str(error)[:200])
            continue
        written += done
        recorded_total.inc(done)
    return written, failed


async def summarise_before_erasure(session: AsyncSession, project_id: str) -> int:
    """The runs of a project or a space about to be erased that the pass has not written yet: written in the
    erasure's own transaction, or their rows go with no entry. Within `RECENT`, as the pass."""
    ids = (
        await session.execute(
            select(Run.id)
            .where(Run.project_id == project_id, *unsummarised(), ended_at() >= utcnow() - RECENT)
            .order_by(ended_at())
        )
    ).scalars()
    written = 0
    for run_id in ids.all():
        written += await summarise(session, run_id)
    return written


async def record_finished(
    *, now: datetime | None = None, limit: int = 200, scope: Scope = session_scope
) -> int:
    """The recent runs that have settled and have no entry, about `limit` at most; how many were written."""
    moment = now or utcnow()
    written, _ = await summarise_pages(
        ended_at() <= moment - SETTLE,
        ended_at() >= moment - RECENT,
        or_(Run.spend_collected.is_(True), ended_at() <= moment - SPEND_WAIT),
        backfilled=False,
        page=limit,
        limit=limit,
        scope=scope,
    )
    return written


async def run_audit_loop(interval_s: float) -> None:
    """Background task of the API (every replica). The first pass waits one interval."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            await record_finished()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.warning("run.summary_pass_failed", error=str(error)[:200])
