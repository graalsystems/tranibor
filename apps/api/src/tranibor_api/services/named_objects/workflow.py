# SPDX-License-Identifier: Apache-2.0
"""A project's active workflow, read with its project. Its name is unique per project only: `project/name`."""

from __future__ import annotations

from sqlalchemy import select

from ...db.models import Project, WorkflowDef
from ..global_search import readable_projects
from .base import DESCRIBED_MAX, Asker, Named, Query
from .matching import contains, ordered


def _named(workflow: WorkflowDef, project: str) -> Named:
    return Named(
        "workflow",
        f"{project}/{workflow.name}",
        workflow.name,
        detail=project,
        project=project,
        row=workflow,
    )


class _Workflows:
    kind = "workflow"
    inside = frozenset({"project"})
    reader = "platform_describe_workflow"

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        projects = readable_projects(who.principal, who.organisation).with_only_columns(Project.id)
        names = (WorkflowDef.name,)
        first = WorkflowDef.project_id == who.project.id if who.project else None
        wanted = (
            select(WorkflowDef, Project.slug)
            .join(Project, Project.id == WorkflowDef.project_id)
            .where(WorkflowDef.project_id.in_(projects), WorkflowDef.is_active.is_(True))
        )
        if query.within:
            wanted = wanted.where(WorkflowDef.project_id == query.within.row.id)
        if query.words:
            wanted = wanted.where(contains(query.words, *names))
        order = ordered(query.words, names, first, WorkflowDef.updated_at.desc(), WorkflowDef.id)
        rows = (await who.session.execute(wanted.order_by(*order).limit(query.limit + 1))).all()
        return [_named(row, slug) for row, slug in rows[: query.limit]], len(rows) > query.limit

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        slug, _, name = ref.partition("/")
        projects = readable_projects(who.principal, who.organisation).where(Project.slug == slug)
        row = (
            await who.session.execute(
                select(WorkflowDef).where(
                    WorkflowDef.project_id.in_(projects.with_only_columns(Project.id)),
                    WorkflowDef.name == name,
                    WorkflowDef.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        return _named(row, slug) if row is not None else None

    async def describe(self, who: Asker, named: Named) -> str:
        workflow: WorkflowDef = named.row
        head = f"Workflow {workflow.name} v{workflow.version} of project {named.project}"
        return f"{head}\n{workflow.yaml}"[:DESCRIBED_MAX]


KIND = _Workflows()
