# SPDX-License-Identifier: Apache-2.0
"""What placement reads and writes on the platform's side (ADR 0262 §7-8, ADR 0248 §1).

The rule is `tranibor_core.placement`; the orchestrator's `activities/placement.py` applies it at the start of
`prepare_stage`. This module gives it the facts and keeps its record:

- `runner_of`: the work owner's personal runner in the run's organisation (`outposts.owner_user_id`), its
  status, and whether one of its machines polled within the poll window (`services.outposts.presence`).
  Nobody else's: the runner is looked up by the work owner, never by the initiator.
- `name_of`: how the work owner is named in a refusal or a reason: their display name, else their address.
- `acting_for`: the run's `on_behalf_of` (ADR 0248 §1): `responsible:<user_id>` for the person who accepted
  the work item, `delegation:<id>` for a standing task under its delegation, `initiator:<user_id>` for a
  person who started the work (ADR 0097 §1: `person:`, `mcp:`, `trial:`, a fan-out child's parent
  followed), else nothing. `work_owner_of`: the run's `work_owner_user_id`: a personal space's owner, else
  the accepted responsible person, else nothing.
- `record`: the four columns beside the run's chain (`executed_at`, `credential`, `work_owner_user_id`,
  `on_behalf_of`); `journal`, the `placement.decided` line of its journal (ADR 0262 §7 calls it
  `run.placement`), the platform's, once.

The orchestrator's session is the platform's (`*`); a personal runner's machines are read under its outpost's
name (`in_outpost_scope`), as every reader of them does.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.enums import OutpostInstanceStatus
from tranibor_core import utcnow
from tranibor_core.placement import Placement, RunnerSeen
from tranibor_core.run_journal import RUN_PLACEMENT

from ..db.models import Outpost, OutpostInstance, Run, RunEvent, User, WorkItem
from ..db.session import in_outpost_scope
from ..knowledge.on_behalf import UNREAD, accepted_holder, acts_for_item, work_owner_of
from .outposts import POLL_WINDOW_S, _aware, presence


async def runner_of(session: AsyncSession, org_id: str, user_id: str) -> RunnerSeen | None:
    """The person's own runner in the organisation, as placement reads it; None when they have none."""
    runner = (
        await session.execute(
            select(Outpost).where(Outpost.org_id == org_id, Outpost.owner_user_id == user_id)
        )
    ).scalar_one_or_none()
    if runner is None:
        return None
    seen = await presence(session, runner)
    # What its machines announced at their last poll, those still approved: placement follows the modes a
    # machine runs (S89-51). Machines seen within the poll window say what is offered now; when none was, the
    # runner is offline and is placed on what its approved machines last said.
    floor = utcnow() - timedelta(seconds=POLL_WINDOW_S)
    async with in_outpost_scope(session, runner.id):
        announced = (
            await session.execute(
                select(OutpostInstance.run_modes, OutpostInstance.last_seen_at).where(
                    OutpostInstance.outpost_id == runner.id,
                    OutpostInstance.status == OutpostInstanceStatus.ACTIVE.value,
                )
            )
        ).all()
    live = [
        each for each in announced if each.last_seen_at is not None and _aware(each.last_seen_at) >= floor
    ]
    modes = sorted({str(mode) for each in live or announced for mode in each.run_modes or []})
    return RunnerSeen(
        outpost_id=str(runner.id), status=str(runner.status), online=seen.online, modes=tuple(modes)
    )


async def name_of(session: AsyncSession, user_id: str | None) -> str:
    """How a person is named in a refusal a person reads: their display name, else their address."""
    if not user_id:
        return "nobody"
    row = (
        await session.execute(select(User.display_name, User.email).where(User.id == user_id))
    ).one_or_none()
    if row is None:
        return "its owner"
    return str(row.display_name or row.email)


async def acting_for(
    session: AsyncSession, org_id: str, item: WorkItem, holder: User | None = UNREAD
) -> str | None:
    """The subject the run acts for (ADR 0248 §1), by the rule restricted reads use (`acts_for_item`): None
    when nobody stands behind it (a token, an automation, a rule without its delegation, an offer that was not
    accepted) or the person has no account. `holder` is the accepted holder when the caller read it once
    for both this and `work_owner_of`."""
    return (await acts_for_item(session, org_id, item, holder)).ref


def record(run: Run, placement: Placement) -> None:
    """The placement on the run's row, beside its chain (ADR 0262 §7): a snapshot, never `StageInput`."""
    run.executed_at = placement.executed_at
    run.credential = placement.credential.value
    run.work_owner_user_id = placement.work_owner_user_id
    run.on_behalf_of = placement.on_behalf_of


async def journal(session: AsyncSession, run_id: str, placement: Placement) -> None:
    """The run's `placement.decided` line, once, even when the step is prepared again. Numbered below every
    line already there, as the platform's lines before a run starts are: a run numbers its own from 1."""
    already = (
        await session.execute(
            select(func.count()).where(RunEvent.run_id == run_id, RunEvent.type == RUN_PLACEMENT)
        )
    ).scalar_one()
    if already:
        return
    lowest = (
        await session.execute(
            select(func.min(RunEvent.seq)).where(RunEvent.run_id == run_id, RunEvent.seq < 0)
        )
    ).scalar()
    payload: dict[str, Any] = placement.journal()
    session.add(
        RunEvent(run_id=run_id, seq=int(lowest or 0) - 1, type=RUN_PLACEMENT, payload=payload, ts=utcnow())
    )


async def _placement_line(session: Any, run_id: str) -> dict[str, Any]:
    """The run's `placement.decided` payload, empty for a run with no such line."""
    payload = (
        (
            await session.execute(
                select(RunEvent.payload).where(RunEvent.run_id == run_id, RunEvent.type == RUN_PLACEMENT)
            )
        )
        .scalars()
        .first()
    )
    return dict(payload or {})


async def placed_mode(session: Any, run_id: str) -> str | None:
    """The mode a run was placed in on its work owner's runner (`docker` or `native`), read from its
    `placement.decided` line: the journal is where placement recorded it. None for a run with no such line."""
    mode = (await _placement_line(session, run_id)).get("mode")
    return str(mode) if mode else None


async def placed_under(session: Any, run_id: str) -> str | None:
    """The effective `sandbox.personal_runner.placement` the run was placed under (`never`, `preferred`,
    `required`), read from its `placement.decided` line; None for a run with no such line."""
    placement = (await _placement_line(session, run_id)).get("placement")
    return str(placement) if placement else None


__all__ = [
    "accepted_holder",
    "acting_for",
    "journal",
    "name_of",
    "placed_mode",
    "placed_under",
    "record",
    "runner_of",
    "work_owner_of",
]
