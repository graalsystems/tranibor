# SPDX-License-Identifier: Apache-2.0
"""The schedule of a page of a person's artifacts, and what each asks of them (S108-04, ADR 0356 §5):
`ArtifactHead.schedule`.

Read for one page at a time in batched queries, never one per artifact: the schedules, the last runs, the
revisions their schedules run and the delegations. The reads a revision makes in its owner's name are judged
once per organisation and assistant, over the operations all its rows name together. Only an artifact with a
schedule pays for any of it.

Whether an agreement holds is read from the delegation's row (live, not expired, covering the reads), as the
last judgement of `assistant_delegations.check` left it: a list does not judge each one again. The
automation's page does, and a scheduled run does before it starts.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.make import Recipe, RecipeTool, tool_names

from ..db.models import (
    AgentSessionRecord,
    ArtifactSchedule,
    AssistantInstallation,
    Delegation,
)
from ..rbac import Principal
from ..schemas.person_artifacts import ArtifactHeadSchedule, ScheduleAttention, ScheduleState
from . import automation_delegations, automations, make_again, make_jobs, person_artifacts
from .assistant_delegations import ACTIVE, remind_days_of


async def of_heads(
    session: AsyncSession, principal: Principal, listed: Sequence[person_artifacts.Listed]
) -> dict[str, ArtifactHeadSchedule]:
    """The schedule of each of `listed` (heads a door returned to their owner) that has one, by id."""
    ids = [each.head.id for each in listed]
    if not ids:
        return {}
    rows = await session.execute(
        select(ArtifactSchedule).where(
            ArtifactSchedule.artifact_id.in_(ids), ArtifactSchedule.owner_user_id == principal.user_id
        )
    )
    schedules = {row.artifact_id: row for row in rows.scalars()}
    if not schedules:
        return {}
    heads = {each.head.id: each for each in listed if each.head.id in schedules}
    states = await automations.last_run_states(session, list(schedules.values()))
    recipes = await _recipes(session, heads, list(schedules.values()))
    now = utcnow()
    agreements = await _agreements(session, principal, [heads[i] for i in schedules], recipes, now=now)

    found: dict[str, ArtifactHeadSchedule] = {}
    for artifact_id, schedule in schedules.items():
        each = heads[artifact_id]
        lacks, ends_at, ends_soon = agreements.get(artifact_id, (False, None, False))
        state: ScheduleState = (
            "suspended"
            if schedule.suspended_at is not None
            else "stopped"
            if schedule.stopped
            else "on"
            if schedule.enabled
            else "off"
        )
        last = states.get(schedule.id)
        # One its owner turned off asks for nothing of what running it needs.
        runs = state != "off"
        attention: ScheduleAttention | None = (
            "suspended"
            if state == "suspended"
            else "stopped"
            if state == "stopped"
            else "agreement_required"
            if runs and lacks
            else "last_run_failed"
            if runs and last == "failed"
            else "agreement_ends"
            if runs and ends_soon
            else "to_publish"
            if each.shared and each.version != each.head.published_version
            else None
        )
        found[artifact_id] = ArtifactHeadSchedule(
            cron=schedule.cron,
            timezone=schedule.timezone,
            state=state,
            next_run_at=make_again.next_window(schedule, now) if state == "on" else None,
            last_run_at=schedule.last_run_at,
            last_run_state=last,
            agreement_ends_at=ends_at,
            attention=attention,
        )
    return found


async def _recipes(
    session: AsyncSession, heads: dict[str, person_artifacts.Listed], schedules: list[ArtifactSchedule]
) -> dict[str, Recipe]:
    """The recipe each schedule runs, by artifact id."""
    rows = await person_artifacts.scheduled_revisions(
        session, [(heads[s.artifact_id].head, s.version) for s in schedules]
    )
    return {
        artifact_id: recipe
        for artifact_id, row in rows.items()
        if (recipe := make_jobs.recipe_of(row)) is not None
    }


async def _installations(
    session: AsyncSession, listed: list[person_artifacts.Listed]
) -> dict[str, AssistantInstallation]:
    """The assistant that runs each head's recipe, as `automation_delegations` finds it (its discussion's,
    else the head's), by artifact id."""
    heads = [each.head for each in listed]
    rows = await session.execute(
        select(AgentSessionRecord.id, AgentSessionRecord.installation_id).where(
            AgentSessionRecord.id.in_([head.origin for head in heads])
        )
    )
    of_origin = {str(origin): installation for origin, installation in rows.tuples()}
    wanted = {head.id: of_origin.get(head.origin) or head.installation_id for head in heads}
    found = await session.execute(
        select(AssistantInstallation).where(
            AssistantInstallation.id.in_(sorted({i for i in wanted.values() if i}))
        )
    )
    by_id = {row.id: row for row in found.scalars()}
    return {artifact_id: by_id[i] for artifact_id, i in wanted.items() if i and i in by_id}


async def _agreements(
    session: AsyncSession,
    principal: Principal,
    listed: list[person_artifacts.Listed],
    recipes: dict[str, Recipe],
    *,
    now: datetime,
) -> dict[str, tuple[bool, datetime | None, bool]]:
    """By artifact id, for those whose revision reads in its owner's name: whether it lacks an agreement,
    when the one that holds ends, and whether that is within the reminder's delay."""
    reading = [each for each in listed if (r := recipes.get(each.head.id)) is not None and r.tools]
    if not reading:
        return {}
    installations = await _installations(session, reading)
    groups: dict[tuple[str, str], list[Any]] = {}
    for head in (each.head for each in reading):
        if head.id in installations:
            groups.setdefault((head.org_id, installations[head.id].id), []).append(head)
    needed: dict[str, list[dict[str, Any]]] = {}
    for (_, installation_id), group in groups.items():
        # Each operation is judged on its own, so one judgement of them all, each once, serves every row.
        named_by_connector: dict[str, set[str]] = {}
        for head in group:
            for tool in recipes[head.id].tools:
                named_by_connector.setdefault(tool.connector, set()).update(tool.operations)
        together = recipes[group[0].id].model_copy(
            update={
                "tools": [
                    # Built without the validators: the union may pass a single recipe's bounds.
                    RecipeTool.model_construct(connector=connector, operations=sorted(operations))
                    for connector, operations in sorted(named_by_connector.items())
                ]
            }
        )
        agreement, _ = await automation_delegations.reads_of(session, group[0], together, installation_id)
        for head in group:
            named = set(tool_names(list(recipes[head.id].tools)))
            own = [
                {**entry, "operations": operations}
                for entry in agreement
                if (
                    operations := sorted({o for o in entry["operations"] if f"{entry['need']}__{o}" in named})
                )
            ]
            if own:
                needed[head.id] = own
    if not needed:
        return {}
    rows = await session.execute(
        select(Delegation)
        .where(
            Delegation.artifact_id.in_(sorted(needed)),
            Delegation.user_id == principal.user_id,
            Delegation.revoked_at.is_(None),
        )
        .order_by(Delegation.granted_at.desc(), Delegation.id)
    )
    live = list(rows.scalars())
    found: dict[str, tuple[bool, datetime | None, bool]] = {}
    for artifact_id, agreement in needed.items():
        held = next(
            (
                d
                for d in live
                if d.artifact_id == artifact_id
                and d.status == ACTIVE
                and _aware(d.expires_at) > now
                and not automation_delegations.uncovered(d, agreement)
            ),
            None,
        )
        if held is None:
            found[artifact_id] = (True, None, False)
            continue
        ends_at = _aware(held.expires_at)
        soon = ends_at - now <= timedelta(days=remind_days_of(installations[artifact_id]))
        found[artifact_id] = (False, ends_at, soon)
    return found


def _aware(moment: datetime) -> datetime:
    """SQLite gives a date back without its zone: it is UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


__all__ = ["of_heads"]
