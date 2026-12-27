# SPDX-License-Identifier: Apache-2.0
"""A run, by the rule of its routes (`run_access`). It has no name: its item's key, its stage and when."""

from __future__ import annotations

from sqlalchemy import select

from ...db.models import Project, Run, WorkItem
from ...errors import ApiError
from ..global_search import readable_projects
from ..run_access import readable_run
from .base import DESCRIBED_MAX, Asker, Named, Query
from .matching import contains, ordered
from .readable import first_readable


def _named(run: Run, item: WorkItem, project: str) -> Named:
    at = run.started_at or run.created_at
    return Named(
        "run",
        run.id,
        f"{item.tracker_key} · {run.stage_role} · {at:%Y-%m-%d %H:%M}",
        detail=item.title,
        codes=(run.status,),
        project=project,
        marks=tuple(item.restricted_knowledge or ()),
        row=run,
    )


class _Runs:
    kind = "run"
    inside = frozenset({"project", "work_item"})
    reader = "platform_summarize_run"

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        projects = readable_projects(who.principal, who.organisation).with_only_columns(Project.id)
        names = (WorkItem.tracker_key, WorkItem.title)
        first = Run.project_id == who.project.id if who.project else None
        wanted = (
            select(Run, WorkItem, Project.slug)
            .join(WorkItem, WorkItem.id == Run.work_item_id)
            .join(Project, Project.id == Run.project_id)
            .where(Run.project_id.in_(projects), WorkItem.state != "trial")
        )
        if query.within:
            column = Run.work_item_id if query.within.kind == "work_item" else Run.project_id
            wanted = wanted.where(column == query.within.row.id)
        if query.words:
            wanted = wanted.where(contains(query.words, *names))
        order = ordered(query.words, names, first, Run.created_at.desc(), Run.id)
        rows, more = await first_readable(who, wanted.order_by(*order), lambda row: row[1], query.limit)
        return [_named(run, item, slug) for run, item, slug in rows], more

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        try:
            run, project = await readable_run(who.session, ref, who.principal)
        except ApiError:
            return None
        item = await who.session.get(WorkItem, run.work_item_id)
        if item is None or project.org_id != who.organisation.id:
            return None
        return _named(run, item, project.slug)

    async def describe(self, who: Asker, named: Named) -> str:
        run: Run = named.row
        summary = (run.result or {}).get("summary") or ""
        return f"Run {named.title}\nstatus: {run.status}\n{summary}".strip()[:DESCRIBED_MAX]


KIND = _Runs()
