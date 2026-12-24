# SPDX-License-Identifier: Apache-2.0
"""A finding, read with its project and, under a marked work item, by that item's readers."""

from __future__ import annotations

from sqlalchemy import select

from ...db.models import Finding, Project, WorkItem
from ..finding_access import readable_finding
from ..global_search import readable_projects
from .base import DESCRIBED_MAX, Asker, Named, Query
from .matching import contains, ordered
from .readable import first_readable


def _named(finding: Finding, origin: WorkItem | None, project: str) -> Named:
    return Named(
        "finding",
        finding.id,
        finding.title,
        detail=f"{finding.severity} · {finding.status}",
        project=project,
        marks=tuple((origin.restricted_knowledge if origin else None) or ()),
        row=finding,
    )


class _Findings:
    kind = "finding"
    inside = frozenset({"project", "work_item"})
    reader = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        projects = readable_projects(who.principal, who.organisation).with_only_columns(Project.id)
        names = (Finding.title,)
        first = Finding.project_id == who.project.id if who.project else None
        wanted = (
            select(Finding, WorkItem, Project.slug)
            .join(Project, Project.id == Finding.project_id)
            .outerjoin(WorkItem, WorkItem.id == Finding.origin_work_item_id)
            .where(Finding.project_id.in_(projects))
        )
        if query.within:
            column = Finding.origin_work_item_id if query.within.kind == "work_item" else Finding.project_id
            wanted = wanted.where(column == query.within.row.id)
        if query.words:
            wanted = wanted.where(contains(query.words, *names))
        order = ordered(query.words, names, first, Finding.created_at.desc(), Finding.id)
        rows, more = await first_readable(who, wanted.order_by(*order), lambda row: row[1], query.limit)
        return [_named(finding, origin, slug) for finding, origin, slug in rows], more

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        finding = await who.session.get(Finding, ref)
        if finding is None:
            return None
        projects = readable_projects(who.principal, who.organisation).where(Project.id == finding.project_id)
        project = (await who.session.execute(projects)).scalar_one_or_none()
        if project is None or not await readable_finding(who.session, who.principal, finding, project.org_id):
            return None
        held = finding.origin_work_item_id
        return _named(finding, await who.session.get(WorkItem, held) if held else None, project.slug)

    async def describe(self, who: Asker, named: Named) -> str:
        finding: Finding = named.row
        lines = [
            f"Finding: {finding.title} ({finding.type}, {finding.severity}, {finding.status})",
            finding.evidence,
            f"Suggested fix: {finding.suggested_fix}" if finding.suggested_fix else "",
        ]
        return "\n".join(lines).strip()[:DESCRIBED_MAX]


KIND = _Findings()
