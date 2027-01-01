# SPDX-License-Identifier: Apache-2.0
"""What the agents of each project learnt, and whether their memory works (#2776).

`/memories` listed the organisation's global memories only. What runs write lands in each project's
`shared` memory, so an organisation without a global memory read "no memory" however much its agents
had learnt. And a memory backend that stopped answering (its embedding provider out of credit, on
dev) left no trace in the product: ingestion failed in the orchestrator, every context pack came back
empty, and the page said nothing.

For each project the caller may read, this says whether memory is on, whether its loop's last cycle
succeeded (read from what the loop stored: no search is made on a page load, each one is a billed
embedding), how many proposals wait for review, and how many of the recent runs received at least one
memory in their context pack. A provider's raw error goes only to who may manage the memory.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..db.models import Organization, Project, Run
from ..errors import ApiError
from ..rbac import Permission, Principal
from ..schemas import ProjectMemorySummary
from .definitions import effective_policy
from .memory_access import pending_page, project_adapter
from .spaces import listed

#: How long the queue may take to be read before it is said to be unreadable.
PROBE_TIMEOUT_S = 5.0
#: How many project queues are read at once.
CONCURRENCY = 4
#: The queue is counted up to this many proposals; beyond, `pending_more` says so.
PENDING_COUNTED = 100


def memories_in(pack: Any) -> int:
    """The number of memories a run's context pack carried (0 for no pack, or a pack of another shape)."""
    if not isinstance(pack, dict):
        return 0
    memories = pack.get("memories")
    return len(memories) if isinstance(memories, list) else 0


async def _pending(adapter: Any, namespace: str) -> tuple[int | None, bool]:
    from ..deps import Page

    try:
        rows, meta = await asyncio.wait_for(
            pending_page(adapter, namespace, Page(limit=PENDING_COUNTED)), PROBE_TIMEOUT_S
        )
    except Exception:
        return None, False
    return len(rows), meta.has_more


Feeding = tuple[int, int, datetime | None]


async def _feeding(session: AsyncSession, project_id: str, since: datetime) -> Feeding:
    """Runs created since `since`, those whose context pack carried a memory, and the last of them."""
    rows = (
        await session.execute(
            select(Run.created_at, Run.context_pack).where(
                Run.project_id == project_id, Run.created_at >= since
            )
        )
    ).all()
    fed = [created for created, pack in rows if memories_in(pack) > 0]
    return len(rows), len(fed), max(fed) if fed else None


async def _close(adapter: Any) -> None:
    closer = getattr(adapter, "aclose", None)
    if closer is not None:
        await closer()


async def summaries(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    projects: list[Project],
    weeks: int,
) -> list[ProjectMemorySummary]:
    """One summary per project. The database is read first, one project after the other (a session is
    not shared between tasks); the queues are then read a few at a time, each bounded in time."""
    since = utcnow() - timedelta(weeks=weeks)
    from ..db.models import MemoryIngestionRecord

    ingestions = {
        row.project_id: row
        for row in (
            await session.execute(
                select(MemoryIngestionRecord).where(
                    MemoryIngestionRecord.project_id.in_([p.id for p in projects])
                )
            )
        ).scalars()
    }
    prepared: list[tuple[Project, bool, Any, Feeding, str]] = []
    for project in projects:
        policy = await effective_policy(session, project.id)
<<<<<<< HEAD
        adapter = None
        build_error = ""
        if policy.memory.enabled:
            try:
                adapter = await project_adapter(session, project.id, project.slug, organisation.slug)
            except ApiError as error:  # one project's unreadable secret fails that project, not the page
                build_error = error.detail or error.title
        prepared.append(
            (project, policy.memory.enabled, adapter, await _feeding(session, project.id, since), build_error)
=======
        adapter = (
            await project_adapter(session, project, organisation.slug) if policy.memory.enabled else None
>>>>>>> main
        )

    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(
        project: Project, enabled: bool, adapter: Any, feeding: Feeding, build_error: str
    ) -> ProjectMemorySummary:
        runs, fed, last_fed = feeding
        ingestion = ingestions.get(project.id)
        manage = principal.can(Permission.MEMORY_WRITE, organisation.slug, project.slug)
        failing = ingestion_failing(ingestion)
        error = (ingestion.last_error or "") if ingestion else ""
        reads_failing = read_failing(ingestion)
        detail = _detail(ingestion, failing, reads_failing)
        if build_error:
            detail = "; ".join(part for part in (build_error, detail) if part)
        summary = ProjectMemorySummary(
            project=project.slug,
            name=project.name,
            enabled=enabled,
            can_manage=manage,
            # What the loop last did, not a search: a memory whose cycle failed does not learn.
            # A memory the runs cannot read fails as surely as one that does not learn (#3544).
            health=("failing" if failing or reads_failing or build_error else "ok") if enabled else "off",
            health_detail=detail[:200] if manage and enabled else "",
            runs=runs,
            runs_fed=fed,
            last_fed_at=last_fed,
            ingestion_failing=failing,
            last_ingested_at=ingestion.last_success_at if ingestion else None,
            ingestion_failed_at=ingestion.last_failure_at if ingestion else None,
            # The provider's raw message names its endpoint and its account: managers only.
            ingestion_error=error if manage else "",
        )
        if adapter is None:
            return summary
        try:
            async with gate:
                pending, more = await _pending(adapter, project.slug)
        finally:
            await _close(adapter)
        return summary.model_copy(update={"pending": pending, "pending_more": more})

    return list(await asyncio.gather(*(one(*row) for row in prepared)))


async def readable_projects(
    session: AsyncSession, principal: Principal, organisation: Organization
) -> list[Project]:
    """The organisation's listed, not archived projects the caller may read, by slug."""
    rows = (
        await session.execute(
            select(Project)
            .where(Project.org_id == organisation.id, Project.status != "archived", listed())
            .order_by(Project.slug)
        )
    ).scalars()
    return [p for p in rows if principal.can(Permission.PROJECT_READ, organisation.slug, p.slug)]


# -- the memory loop's last cycle (#2776) ------------------------------------------------------------------


def ingestion_failing(row: Any) -> bool:
    """The last cycle failed: a failure, and no success since (no row: never ran, so not failing)."""
    return bool(row is not None and row.failing)


def read_failing(row: Any) -> bool:
    """The last read of a run failed, and none answered since (#3544)."""
    return bool(row is not None and row.read_failing)


def _detail(row: Any, ingestion: bool, reads: bool) -> str:
    """What failed, in the backend's words: the reads first (the runs go without memory), then the loop."""
    parts = []
    if reads:
        parts.append(f"reads: {row.read_error or 'failed'}")
    if ingestion:
        parts.append(row.last_error or "")
    return "; ".join(p for p in parts if p)


async def failing_ingestions(
    session: AsyncSession, principal: Principal, organisation: Organization
) -> list[ProjectMemorySummary]:
    """The projects whose memory loop's last cycle failed, or whose runs' last read of it failed (#3544),
    that the caller may manage (a reader cannot act on it, so the inbox does not tell them): one query, no
    backend asked, so it can count on every page."""
    from ..db.models import MemoryIngestionRecord

    rows = (
        await session.execute(
            select(Project, MemoryIngestionRecord)
            .join(MemoryIngestionRecord, MemoryIngestionRecord.project_id == Project.id)
            .where(
                Project.org_id == organisation.id,
                Project.status != "archived",
                listed(),
                MemoryIngestionRecord.last_failure_at.is_not(None)
                | MemoryIngestionRecord.read_failure_at.is_not(None),
            )
            .order_by(Project.slug)
        )
    ).all()
    # A memory switched off no longer learns: a failure kept from before is not an alert (the policy rules).
    live = [
        (project, row)
        for project, row in rows
        if (ingestion_failing(row) or read_failing(row))
        and principal.can(Permission.MEMORY_WRITE, organisation.slug, project.slug)
        and (await effective_policy(session, project.id)).memory.enabled
    ]
    return [
        ProjectMemorySummary(
            project=project.slug,
            name=project.name,
            enabled=True,
            can_manage=True,
            health="failing",
            health_detail=_detail(row, ingestion_failing(row), read_failing(row))[:200],
            ingestion_failing=ingestion_failing(row),
            last_ingested_at=row.last_success_at,
            ingestion_failed_at=row.last_failure_at if ingestion_failing(row) else None,
            ingestion_error=(row.last_error or "") if ingestion_failing(row) else "",
        )
        for project, row in live
    ]
