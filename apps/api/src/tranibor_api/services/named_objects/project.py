# SPDX-License-Identifier: Apache-2.0
"""A project, by `listProjects`' rule; a member's space is listed to nobody, so it is not named."""

from __future__ import annotations

from sqlalchemy import case, or_, select

from ...db.models import Project
from ...errors import ApiError
from ...schemas.assistants import ConversationScope
from ..conversation_scope import resolve_scope
from ..global_search import readable_projects
from ..spaces import listed
from .base import DESCRIBED_MAX, Asker, Named, Query
from .matching import contains, ordered

ARCHIVED = "archived"


def _named(project: Project) -> Named:
    return Named(
        "project",
        project.slug,
        project.name or project.slug,
        detail=project.slug,
        codes=(ARCHIVED,) if project.status == ARCHIVED else (),
        project=project.slug,
        opens=True,
        row=project,
    )


class _Projects:
    kind = "project"
    inside: frozenset[str] = frozenset()
    reader = "platform_project_overview"

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        names = (Project.slug, Project.name)
        first = Project.id == who.project.id if who.project else None
        wanted = readable_projects(who.principal, who.organisation)
        if query.words:
            wanted = wanted.where(contains(query.words, *names))
        else:  # an archived project is found by its name; nobody meets it by chance
            wanted = wanted.where(Project.status != ARCHIVED)
        last = case((Project.status == ARCHIVED, 1), else_=0)
        order = [last, *ordered(query.words, names, first, Project.updated_at.desc(), Project.slug)]
        rows = await who.session.execute(wanted.order_by(*order).limit(query.limit + 1))
        found = [_named(row) for row in rows.scalars()]
        return found[: query.limit], len(found) > query.limit

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        found = (
            (
                await who.session.execute(
                    select(Project).where(
                        Project.org_id == who.organisation.id,
                        listed(),
                        or_(Project.id == ref, Project.slug == ref),
                    )
                )
            )
            .scalars()
            .first()
        )
        if found is None:
            return None
        scope = ConversationScope(kind="project", ref=found.id)
        try:  # the check a discussion about the project passes
            await resolve_scope(who.session, who.principal, who.organisation, scope)
        except ApiError:
            return None
        return _named(found)

    async def describe(self, who: Asker, named: Named) -> str:
        return f"Project {named.row.name} (`{named.ref}`)"[:DESCRIBED_MAX]


KIND = _Projects()
