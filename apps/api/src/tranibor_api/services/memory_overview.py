# SPDX-License-Identifier: Apache-2.0
"""What the agents of each project learnt, and whether their memory works (#2776).

`/memories` listed the organisation's global memories only. What runs write lands in each project's
`shared` memory, so an organisation without a global memory read "no memory" however much its agents
had learnt. And a memory backend that stopped answering (its embedding provider out of credit, on
dev) left no trace in the product: ingestion failed in the orchestrator, every context pack came back
empty, and the page said nothing.

For each project the caller may read, this says whether memory is on, whether its backend answers a
search, how many proposals wait for review, and how many of the recent runs received at least one
memory in their context pack.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..db.models import Organization, Project, Run
from ..rbac import Permission, Principal
from ..schemas import ProjectMemorySummary
from .definitions import effective_policy
from .memory_access import pending_page, project_adapter
from .personal_spaces import listed

#: How long a search may take before the memory is said not to answer. A search embeds its query, so a
#: provider that hangs (retries on a 429, on dev) shows here first.
PROBE_TIMEOUT_S = 5.0
#: The queue is counted up to this many proposals; beyond, `pending_more` says so.
PENDING_COUNTED = 100
_PROBE_QUERY = "memory health probe"


def memories_in(pack: Any) -> int:
    """The number of memories a run's context pack carried (0 for no pack, or a pack of another shape)."""
    if not isinstance(pack, dict):
        return 0
    memories = pack.get("memories")
    return len(memories) if isinstance(memories, list) else 0


async def probe(adapter: Any, namespace: str) -> tuple[str, str]:
    """`ok`, or `failing` with what went wrong: one search, bounded in time."""
    try:
        await asyncio.wait_for(adapter.search(namespace, _PROBE_QUERY, 1), PROBE_TIMEOUT_S)
    except TimeoutError:
        return "failing", f"the memory did not answer a search within {PROBE_TIMEOUT_S:g} s"
    except Exception as error:
        return "failing", f"{type(error).__name__}: {str(error)[:200]}"
    return "ok", ""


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
    session: AsyncSession, organisation: Organization, projects: list[Project], weeks: int
) -> list[ProjectMemorySummary]:
    """One summary per project. The database is read first, one project after the other (a session is
    not shared between tasks); the backends are then asked together, each bounded in time."""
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
    prepared: list[tuple[Project, bool, Any, Feeding]] = []
    for project in projects:
        policy = await effective_policy(session, project.id)
        adapter = (
            await project_adapter(session, project.id, project.slug, organisation.slug)
            if policy.memory.enabled
            else None
        )
        prepared.append((project, policy.memory.enabled, adapter, await _feeding(session, project.id, since)))

    async def one(
        project: Project, enabled: bool, adapter: Any, feeding: tuple[int, int, datetime | None]
    ) -> ProjectMemorySummary:
        runs, fed, last_fed = feeding
        ingestion = ingestions.get(project.id)
        summary = ProjectMemorySummary(
            project=project.slug,
            name=project.name,
            enabled=enabled,
            health="off",
            runs=runs,
            runs_fed=fed,
            last_fed_at=last_fed,
            ingestion_failing=ingestion_failing(ingestion),
            last_ingested_at=ingestion.last_success_at if ingestion else None,
            ingestion_failed_at=ingestion.last_failure_at if ingestion else None,
            ingestion_error=(ingestion.last_error or "") if ingestion else "",
        )
        if adapter is None:
            return summary
        try:
            (health, detail), (pending, more) = await asyncio.gather(
                probe(adapter, project.slug), _pending(adapter, project.slug)
            )
        finally:
            await _close(adapter)
        return summary.model_copy(
            update={"health": health, "health_detail": detail, "pending": pending, "pending_more": more}
        )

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


async def failing_ingestions(
    session: AsyncSession, principal: Principal, organisation: Organization
) -> list[ProjectMemorySummary]:
    """The readable projects whose memory loop's last cycle failed: one query, no backend asked, so the
    inbox can count them on every page."""
    from ..db.models import MemoryIngestionRecord

    rows = (
        await session.execute(
            select(Project, MemoryIngestionRecord)
            .join(MemoryIngestionRecord, MemoryIngestionRecord.project_id == Project.id)
            .where(
                Project.org_id == organisation.id,
                Project.status != "archived",
                listed(),
                MemoryIngestionRecord.last_failure_at.is_not(None),
            )
            .order_by(Project.slug)
        )
    ).all()
    # A memory switched off no longer learns: a failure kept from before is not an alert (the policy rules).
    live = [
        (project, row)
        for project, row in rows
        if ingestion_failing(row)
        and principal.can(Permission.PROJECT_READ, organisation.slug, project.slug)
        and (await effective_policy(session, project.id)).memory.enabled
    ]
    return [
        ProjectMemorySummary(
            project=project.slug,
            name=project.name,
            enabled=True,
            health="failing",
            ingestion_failing=True,
            last_ingested_at=row.last_success_at,
            ingestion_failed_at=row.last_failure_at,
            ingestion_error=row.last_error or "",
        )
        for project, row in live
    ]
