# SPDX-License-Identifier: Apache-2.0
"""Projection of a project: its DTO and its statistics for the month."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping
from typing import Any, Literal

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import (
    utcnow,
)

from ..db.models import (
    CostLedger,
    Organization,
    Project,
    Run,
    WorkItem,
)
from ..schemas import (
    ProjectDto,
    ProjectStats,
)
from .definitions import active_policy, active_workflow, policy_engine
from .spaces import is_space


def config_revision(name: str, config: dict[str, Any] | None) -> str:
    """An opaque digest of a project's name and configuration: what `PATCH /projects/{id}` takes back as
    `base_revision` to refuse a write made from a stale read (S47-06)."""
    document = json.dumps({"name": name, "config": config or {}}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(document.encode()).hexdigest()[:32]


async def project_dto(
    session: AsyncSession,
    project: Project,
    org_slug: str | None = None,
    *,
    first_pass: Mapping[str, float] | None = None,
) -> ProjectDto:
    """`first_pass`: `first_pass_merge_rates` of a whole page, read once by a caller that lists projects."""
    if org_slug is None:
        org = await session.get(Organization, project.org_id)
        org_slug = org.slug if org else ""
    workflow = await active_workflow(session, project.id)
    policy = await active_policy(session, project.id)
    return ProjectDto(
        id=project.id,
        slug=project.slug,
        org=org_slug,
        name=project.name,
        template_ref=project.template_ref,
        status=project.status,
        config=project.config,
        config_revision=config_revision(project.name, project.config),
        workflow_name=workflow.name if workflow else None,
        policy_name=policy.name if policy else None,
        stats=await project_stats(session, project, first_pass),
        confidential=project.confidential,
        assistant_notes=project.assistant_notes,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


async def project_stats(
    session: AsyncSession, project: Project, first_pass: Mapping[str, float] | None = None
) -> ProjectStats:
    since = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    active = (
        await session.execute(
            select(func.count())
            .select_from(WorkItem)
            .where(WorkItem.project_id == project.id, WorkItem.closed_at.is_(None))
        )
    ).scalar_one()
    cost = (
        await session.execute(
            # What was spent: a demonstration history's lines were never measured (ADR 0216, point 12).
            select(func.coalesce(func.sum(CostLedger.cost_eur), 0.0)).where(
                CostLedger.project_id == project.id, CostLedger.ts >= since, CostLedger.imported.is_(False)
            )
        )
    ).scalar_one()
    return ProjectStats(
        active_work_items=int(active),
        cost_month_eur=round(float(cost), 4),
        first_pass_acceptance_rate=await first_pass_merge_rate(session, project.id)
        if first_pass is None
        else first_pass.get(project.id),
    )


async def first_pass_merge_rates(session: AsyncSession, project_ids: Collection[str]) -> dict[str, float]:
    """Per project, the share of the closed work items whose implementation took a single attempt. An
    imported work item (ADR 0216) is not one: nothing measured its attempts. A project with no closed work
    item has no entry. One query, whatever the number of projects and of closed work items."""
    if not project_ids:
        return {}
    closed = (
        select(WorkItem.project_id, func.max(Run.attempt).label("attempts"))
        .outerjoin(Run, and_(Run.work_item_id == WorkItem.id, Run.stage_role == "implement"))
        .where(
            WorkItem.project_id.in_(project_ids),
            WorkItem.closed_at.is_not(None),
            WorkItem.imported.is_(False),
        )
        .group_by(WorkItem.project_id, WorkItem.id)
        .subquery()
    )
    first = case((or_(closed.c.attempts.is_(None), closed.c.attempts <= 1), 1), else_=0)
    rows = await session.execute(
        select(closed.c.project_id, func.count(), func.sum(first)).group_by(closed.c.project_id)
    )
    return {str(pid): round(int(good) / int(total), 4) for pid, total, good in rows.all()}


async def first_pass_merge_rate(session: AsyncSession, project_id: str) -> float | None:
    """`first_pass_merge_rates` for one project; `None` with no closed work item."""
    return (await first_pass_merge_rates(session, [project_id])).get(project_id)


async def active_project_slugs(*, keeping_memory: bool = False) -> list[str]:
    """The active projects' slugs, across organisations; with `keeping_memory`, only those whose
    policy keeps memory (S51-02)."""
    return [slug for slug, _ in await active_projects(keeping_memory=keeping_memory)]


#: The loops the orchestrator's worker starts per project: the tracker catch-up (`TrackerReconciliation`)
#: and the memory loop (`MemoryIngestion`).
Loop = Literal["reconciliation", "memory"]


async def active_projects(
    *, keeping_memory: bool = False, loop: Loop | None = None, idle: bool = False
) -> list[tuple[str, str]]:
    """`(slug, organisation id)` of the active projects, across organisations; with `keeping_memory`, only
    those whose policy keeps memory (S51-02). The orchestrator worker starts one loop per project, inside
    its organisation's scope (ADR 0225): this is its one entry into the API for both loops (ADR 0099
    counts each import the orchestrator makes of it).

    With `loop`, the projects that need that loop (S105-19, #3843): every team project (the memory loop when
    its policy keeps memory, as `keeping_memory`), but a member's space only when it has something to do: a
    catch-up loop when it declares schedules or holds an open work item, a memory loop when it holds a work
    item at all and its policy keeps memory. Two hundred members' spaces with nothing in them had added two
    hundred loops polling every minute, and starved the `tracker` queue. With `loop` and `idle`, the
    opposite: the active spaces that need no such loop, whose loop the worker stops."""
    from ..db.session import session_scope

    async with session_scope(orgs="*") as session:
        if loop is not None:
            return await _needing(session, loop, idle=idle)
        rows = (
            (
                await session.execute(
                    select(Project.id, Project.slug, Project.org_id).where(Project.status == "active")
                )
            )
            .tuples()
            .all()
        )
        if not keeping_memory:
            return [(slug, org_id) for _, slug, org_id in rows]
        return [
            (slug, org_id)
            for project_id, slug, org_id in rows
            if (await policy_engine(session, project_id)).memory_enabled()
        ]


async def _needing(session: AsyncSession, loop: Loop, *, idle: bool) -> list[tuple[str, str]]:
    """The active projects that need `loop`, or with `idle` the active spaces that need none.

    A space's catch-up loop is wanted for its schedules or an open work item (S105-19). A work item's birth
    starts the loop (`spaces.wake_loops_on_birth`); a schedule cannot be added to a space today (its project
    settings and connector routes answer 404). A route that ever lets a space have a schedule must call
    `temporal.ensure_tracker_reconciliation` when it adds one, or the space waits for the next worker
    start."""
    open_item = exists().where(WorkItem.project_id == Project.id, WorkItem.closed_at.is_(None))
    any_item = exists().where(WorkItem.project_id == Project.id)
    rows = (
        await session.execute(
            select(Project, open_item.label("open_item"), any_item.label("any_item"))
            .where(Project.status == "active")
            .order_by(Project.org_id, Project.slug)
        )
    ).all()
    chosen: list[tuple[str, str]] = []
    for project, has_open_item, has_any_item in rows:
        space = is_space(project)
        if idle and not space:
            continue  # a team project's loops are never stopped here
        if loop == "reconciliation":
            # A space has no repository and no external tracker (`capabilities`): its schedules and its open
            # work items are all a pass catches up.
            needed = not space or bool((project.config or {}).get("schedules")) or bool(has_open_item)
        else:
            # A space with no work item has nothing to ingest; the policy is read only when it matters.
            needed = (not space or bool(has_any_item)) and (
                await policy_engine(session, project.id)
            ).memory_enabled()
        if needed != idle:
            chosen.append((project.slug, project.org_id))
    return chosen
