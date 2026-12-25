# SPDX-License-Identifier: Apache-2.0
"""The runs' capacity and its occupation, as the console's platform page shows it (ADR 0340).

Two sources, read apart:

- the occupation, from the `runs` table: a run not ended is `running` (it holds a slot: an agent's, or a
  `job` step's own, ADR 0332) or `queued` (it waits for one, since its `started_at`, the run's `queued_at`
  in ADR 0326), or for a place under its organisation's limit of agents at work (`place_asked_at`,
  ADR 0379). The database is the one place that knows every executor's runs: no cluster right is needed;
- the settings, from `runner_capacity_reports`: what the executor last said it runs with (its caps, its
  runs' pod, its warm pool), written by the worker that runs it. Only the platform's administrator reads
  them; an organisation's administrator sees the occupation and the wait of their own organisations'
  projects, and nothing of the instance's (the rule decided on 2026-12-20).
"""

from __future__ import annotations

import os
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.runner_capacity import REPORT_EVERY_SECONDS

from ..db.models import Organization, Project, Run, RunnerCapacityReport
from ..db.session import in_platform_scope
from ..schemas import ExecutorCapacity, PlatformCapacity
from ..schemas.platform import ProjectOccupancy

#: `runs.backend` of a `job` step (`tranibor_orchestrator.activities.placement.JOB_BACKEND`): it holds a
#: job's slot, never an agent's (ADR 0332). A test keeps the two equal.
JOB_BACKEND = "job"

#: The statuses of a run not ended: holding a slot, or waiting for one.
RUNNING, QUEUED = "running", "queued"


async def occupancy(session: AsyncSession, orgs: set[str] | None) -> list[ProjectOccupancy]:
    """Per project, its runs holding a slot and waiting for one; `orgs` None reads the whole instance."""
    query = (
        select(
            Organization.slug,
            Project.slug,
            Run.status,
            Run.backend,
            func.count(Run.id),
            func.min(Run.started_at),
            func.count(Run.place_asked_at),
        )
        .join(Project, Project.id == Run.project_id)
        .join(Organization, Organization.id == Project.org_id)
        .where(Run.ended_at.is_(None), Run.status.in_((RUNNING, QUEUED)))
        .group_by(Organization.slug, Project.slug, Run.status, Run.backend)
    )
    if orgs is not None:
        query = query.where(Organization.slug.in_(sorted(orgs)))
    rows: dict[tuple[str, str], ProjectOccupancy] = {}
    for org, project, status, backend, count, oldest, by_limit in (await session.execute(query)).all():
        line = rows.setdefault((str(org), str(project)), ProjectOccupancy(org=str(org), project=str(project)))
        if status == QUEUED:
            line.queued += int(count)
            line.queued_by_organisation_limit += int(by_limit)
            if oldest is not None and (line.oldest_queued_at is None or oldest < line.oldest_queued_at):
                line.oldest_queued_at = oldest
        elif backend == JOB_BACKEND:
            line.jobs_running += int(count)
        else:
            line.agents_running += int(count)
    # The busiest first: the longest wait, then the most runs.
    return sorted(
        rows.values(),
        key=lambda p: (
            p.oldest_queued_at is None,
            p.oldest_queued_at.isoformat() if p.oldest_queued_at else "",
            -(p.agents_running + p.jobs_running + p.queued),
            p.org,
            p.project,
        ),
    )


async def executor_reports(session: AsyncSession) -> list[ExecutorCapacity]:
    """What each executor last said it runs with (the platform's scope only: the table belongs to no one)."""
    async with in_platform_scope(session):
        rows = (
            await session.execute(select(RunnerCapacityReport).order_by(RunnerCapacityReport.executor))
        ).scalars()
        reports: list[dict[str, Any]] = [dict(row.report or {}, reported_at=row.reported_at) for row in rows]
    return [ExecutorCapacity.model_validate(_known(report)) for report in reports]


def _known(report: dict[str, Any]) -> dict[str, Any]:
    """A report written by a newer worker may carry fields this API does not serve yet: they are left out."""
    return {key: value for key, value in report.items() if key in ExecutorCapacity.model_fields}


def dashboard_url() -> str | None:
    """The deployment's capacity dashboard (`monitoring.capacityDashboardUrl`), None when it names none."""
    return os.environ.get("TRANIBOR_CAPACITY_DASHBOARD_URL", "") or None


async def platform_capacity(session: AsyncSession, *, orgs: set[str] | None) -> PlatformCapacity:
    """The page's answer: the whole instance and its settings (`orgs` None), or the occupation of `orgs`."""
    if orgs is None:
        async with in_platform_scope(session):
            projects = await occupancy(session, None)
        executors = await executor_reports(session)
    else:
        projects = await occupancy(session, orgs)
        executors = []
    waits = [p.oldest_queued_at for p in projects if p.oldest_queued_at is not None]
    return PlatformCapacity(
        scope="platform" if orgs is None else "organisations",
        read_at=utcnow(),
        agents_running=sum(p.agents_running for p in projects),
        jobs_running=sum(p.jobs_running for p in projects),
        queued=sum(p.queued for p in projects),
        queued_by_organisation_limit=sum(p.queued_by_organisation_limit for p in projects),
        oldest_queued_at=min(waits) if waits else None,
        projects=projects,
        executors=executors,
        report_every_s=REPORT_EVERY_SECONDS,
        # The deployment's capacity dashboard (`monitoring.capacityDashboardUrl`): the instance's, so its
        # administrator's only.
        dashboard_url=dashboard_url() if orgs is None else None,
    )
