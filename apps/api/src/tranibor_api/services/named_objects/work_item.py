# SPDX-License-Identifier: Apache-2.0
"""A work item, by the question every route that serves one asks (`work_item_access.reads_now`)."""

from __future__ import annotations

from sqlalchemy import select
from tranibor_core.outside import body_for_a_model, item_is_outside, one_line

from ...db.models import Project, WorkItem
from ...errors import ApiError
from ...schemas.assistants import ConversationScope
from ..conversation_scope import resolve_scope
from ..global_search import readable_projects
from ..tickets import states_read
from ..work_item_access import reads_now
from .base import DESCRIBED_MAX, Asker, Named, Query
from .matching import contains, ordered
from .readable import first_readable


def _named(item: WorkItem, project: str, state: str) -> Named:
    return Named(
        "work_item",
        item.id,
        f"{item.tracker_key} {item.title}",
        detail=state,
        project=project,
        opens=True,
        marks=tuple(item.restricted_knowledge or ()),
        row=item,
    )


class _WorkItems:
    kind = "work_item"
    inside = frozenset({"project"})
    reader = "platform_get_work_item"

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        projects = readable_projects(who.principal, who.organisation).with_only_columns(Project.id)
        names = (WorkItem.tracker_key, WorkItem.title)
        first = WorkItem.project_id == who.project.id if who.project else None
        wanted = (
            select(WorkItem, Project.slug)
            .join(Project, Project.id == WorkItem.project_id)
            # A trial's work item belongs to no workflow: the board does not list it.
            .where(WorkItem.project_id.in_(projects), WorkItem.state != "trial")
        )
        if query.within:
            wanted = wanted.where(WorkItem.project_id == query.within.row.id)
        if query.words:
            wanted = wanted.where(contains(query.words, *names))
        order = ordered(query.words, names, first, WorkItem.updated_at.desc(), WorkItem.id)
        rows, more = await first_readable(who, wanted.order_by(*order), lambda row: row[0], query.limit)
        states = await states_read(who.session, [item for item, _ in rows])
        return [_named(item, slug, states[item.id]) for item, slug in rows], more

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        try:  # an id or a tracker key of this organisation
            scope = ConversationScope(kind="work_item", ref=ref)
            _, item_id = await resolve_scope(who.session, who.principal, who.organisation, scope)
        except (ApiError, ValueError):
            return None
        item = await reads_now(who.session, who.principal, item_id or "")
        project = await who.session.get(Project, item.project_id) if item else None
        if item is None or project is None:
            return None
        return _named(item, project.slug, (await states_read(who.session, [item]))[item.id])

    async def describe(self, who: Asker, named: Named) -> str:
        item: WorkItem = named.row
        title = one_line(named.title) if item_is_outside(item) else named.title
        lines = [title, f"state: {named.detail}", f"project: {named.project}"]
        # A fenced body is cut before it is fenced, so that the cut below never takes its closing fence.
        room = DESCRIBED_MAX - len("\n".join(lines)) - 1
        lines.append(body_for_a_model(item, at_most=room) or "")
        return "\n".join(lines).strip()[:DESCRIBED_MAX]


KIND = _WorkItems()
