# SPDX-License-Identifier: Apache-2.0
"""Who reads a run, in one place: every route of a run and `@` (S109-06)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Project, Run, WorkItem
from ..deps import resolve_project
from ..errors import forbidden, not_found
from ..knowledge.marked import readable
from ..rbac import Permission, Principal


async def readable_run(session: AsyncSession, run_id: str, principal: Principal) -> tuple[Run, Project]:
    """The run and its project: 404 when it does not exist, 403 without a role that reads its project."""
    run = await session.get(Run, run_id)
    if run is None:
        raise not_found("Run", run_id)
    project = await session.get(Project, run.project_id)
    if project is None:
        raise not_found("Project", run.project_id)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.PROJECT_READ, org_slug, project.slug):
        raise forbidden()
    item = await session.get(WorkItem, run.work_item_id)
    # Under a marked work item (ADR 0114) the run does not exist for a caller who may not read it.
    if item is not None and not await readable(session, principal, item, project.org_id):
        raise not_found("Run", run_id)
    return run, project
