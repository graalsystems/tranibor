# SPDX-License-Identifier: Apache-2.0
"""The organisation's search (OR-1204-23, ADR 0266): one query, every kind the console lists.

Each kind is read under the SAME rule as its own list route, so the search never finds what the list would
not show: the projects of `listProjects`, the work items and workflows of the projects the caller reads, the
agents of `listAgents` (`visible_clause`), the assistants of `listMyAssistants` (their audience), the skills
and connectors of the organisation's readers, the knowledge bases `visible_to` the caller (a personal base to
its holder alone), the artifacts of the console's Artifacts page (those the caller kept, and those shared
with them, by the door of `person_artifacts`: an administrator finds nobody else's), and the members to who
reads them organisation-wide. A kind the caller may not read is left out, not refused: the search answers
what it may. The rows are under the session's row-level security as everywhere.

A kind is matched with `ILIKE` on its names (a slug, a title, a key, an e-mail), one more row than the limit
is read to say `more`, and nothing else is loaded: no DTO of a list route is built here.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import (
    Agent,
    AssistantInstallation,
    KnowledgeBase,
    KnowledgeGrant,
    Membership,
    Organization,
    OrgConnector,
    Project,
    Skill,
    User,
    WorkflowDef,
    WorkItem,
)
from ..knowledge.access import visible_to
from ..rbac import Permission, Principal
from ..schemas.search import SearchGroup, SearchHit, SearchKind, SearchResults
from . import person_artifacts
from .agent_governance import is_member, visible_clause
from .assistant_access import holds
from .catalogue_rights import hidden_from
from .spaces import listed

#: How many rows of a kind whose rule is not SQL (knowledge bases, assistants) are read to fill a group.
SCAN = 200


def readable_projects(principal: Principal, organisation: Organization) -> Any:
    """`listProjects`' rule: every listed project to a reader of the organisation, else those a project role
    of the caller's own lets them read."""
    org = organisation.slug
    query = select(Project).where(Project.org_id == organisation.id, listed())
    if principal.can(Permission.PROJECT_READ, org):
        return query
    granted = [
        key.partition("/")[2]
        for key in principal.project_roles
        if key.startswith(f"{org}/") and principal.can(Permission.PROJECT_READ, org, key.partition("/")[2])
    ]
    return query.where(Project.slug.in_(granted))


def _cut(kind: SearchKind, hits: list[SearchHit], limit: int) -> SearchGroup | None:
    if not hits:
        return None
    return SearchGroup(kind=kind, items=hits[:limit], more=len(hits) > limit)


async def _projects(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> SearchGroup | None:
    rows = await session.execute(
        readable_projects(principal, organisation)
        .where(
            or_(
                Project.slug.icontains(needle, autoescape=True),
                Project.name.icontains(needle, autoescape=True),
            )
        )
        .order_by(Project.slug)
        .limit(limit + 1)
    )
    return _cut(
        "project",
        [
            SearchHit(kind="project", key=p.slug, title=p.name or p.slug, detail=p.slug)
            for p in rows.scalars()
        ],
        limit,
    )


async def _work_items(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> SearchGroup | None:
    readable = readable_projects(principal, organisation).with_only_columns(Project.id)
    rows = await session.execute(
        select(WorkItem, Project.slug)
        .join(Project, Project.id == WorkItem.project_id)
        .where(
            WorkItem.project_id.in_(readable),
            # A trial's work item belongs to no workflow: the board does not list it (`listWorkItems`).
            WorkItem.state != "trial",
            or_(
                WorkItem.tracker_key.icontains(needle, autoescape=True),
                WorkItem.title.icontains(needle, autoescape=True),
            ),
        )
        .order_by(WorkItem.updated_at.desc(), WorkItem.id)
        .limit(limit + 1)
    )
    return _cut(
        "work_item",
        [
            SearchHit(
                kind="work_item",
                key=item.id,
                title=item.title,
                detail=f"{item.tracker_key} · {item.state}",
                project=slug,
            )
            for item, slug in rows.all()
        ],
        limit,
    )


async def _workflows(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> SearchGroup | None:
    readable = readable_projects(principal, organisation).with_only_columns(Project.id)
    rows = await session.execute(
        select(WorkflowDef.name, Project.slug)
        .join(Project, Project.id == WorkflowDef.project_id)
        .where(
            WorkflowDef.project_id.in_(readable),
            WorkflowDef.is_active.is_(True),
            WorkflowDef.name.icontains(needle, autoescape=True),
        )
        .order_by(WorkflowDef.name, Project.slug)
        .limit(limit + 1)
    )
    return _cut(
        "workflow",
        [
            SearchHit(kind="workflow", key=name, title=name, detail=slug, project=slug)
            for name, slug in rows.all()
        ],
        limit,
    )


async def _artifacts(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> SearchGroup | None:
    """A person's artifacts (S95-16, ADR 0295 §8): the caller's own under the title they have now, with their
    layout; those shared with them under the title they were published under, with the name of who shared
    them, when they have one."""
    found = await person_artifacts.search_heads(session, principal, organisation, needle, limit + 1)
    return _cut(
        "artifact",
        [
            SearchHit(
                kind="artifact",
                key=one.id,
                title=one.title,
                detail=one.layout or one.owner_name,
                layout=one.layout,
            )
            for one in found
        ],
        limit,
    )


async def _agents(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> SearchGroup | None:
    if not is_member(principal, organisation.slug):
        return None
    rows = await session.execute(
        select(Agent)
        .where(
            Agent.org_id == organisation.id,
            await visible_clause(session, principal, organisation),
            or_(
                Agent.slug.icontains(needle, autoescape=True),
                Agent.display_name.icontains(needle, autoescape=True),
            ),
        )
        .order_by(Agent.slug)
        .limit(limit + 1)
    )
    return _cut(
        "agent",
        [
            SearchHit(
                kind="agent", key=a.slug, title=a.display_name or a.slug, detail=a.description or a.slug
            )
            for a in rows.scalars()
        ],
        limit,
    )


async def _assistants(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> SearchGroup | None:
    """The installations of the caller's audience, as `listMyAssistants` gives them."""
    rows = await session.execute(
        select(AssistantInstallation)
        .where(
            AssistantInstallation.org_id == organisation.id,
            or_(
                AssistantInstallation.slug.icontains(needle, autoescape=True),
                AssistantInstallation.assistant_name.icontains(needle, autoescape=True),
            ),
        )
        .order_by(AssistantInstallation.slug)
        .limit(SCAN)
    )
    found = [
        SearchHit(kind="assistant", key=row.slug, title=row.assistant_name, detail=row.slug)
        for row in rows.scalars()
        if holds(principal, Permission.ASSISTANT_USE, organisation.slug, row)
    ]
    return _cut("assistant", found, limit)


async def _skills(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> SearchGroup | None:
    if not principal.can(Permission.PROJECT_READ, organisation.slug):  # `require_skill_reader`
        return None
    rows = await session.execute(
        select(Skill)
        .where(
            Skill.org_id == organisation.id,
            or_(
                Skill.slug.icontains(needle, autoescape=True),
                Skill.description.icontains(needle, autoescape=True),
            ),
        )
        .order_by(Skill.slug)
        .limit(limit + 1)
    )
    return _cut(
        "skill",
        [SearchHit(kind="skill", key=s.slug, title=s.slug, detail=s.description) for s in rows.scalars()],
        limit,
    )


async def _knowledge_bases(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> SearchGroup | None:
    """The bases `visible_to` the caller: the reach or a grant (ADR 0081), not a SQL predicate."""
    if not is_member(principal, organisation.slug):
        return None
    bases = list(
        (
            await session.execute(
                select(KnowledgeBase)
                .where(
                    KnowledgeBase.org_id == organisation.id,
                    or_(
                        KnowledgeBase.slug.icontains(needle, autoescape=True),
                        KnowledgeBase.name.icontains(needle, autoescape=True),
                    ),
                )
                .order_by(KnowledgeBase.slug)
                .limit(SCAN)
            )
        ).scalars()
    )
    grants: dict[str, list[KnowledgeGrant]] = {base.id: [] for base in bases}
    if bases:
        for grant in (
            await session.execute(
                select(KnowledgeGrant).where(KnowledgeGrant.knowledge_base_id.in_(list(grants)))
            )
        ).scalars():
            grants[grant.knowledge_base_id].append(grant)
    found = [
        SearchHit(kind="knowledge_base", key=base.slug, title=base.name or base.slug, detail=base.description)
        for base in bases
        if visible_to(principal, organisation.slug, base, grants[base.id])
    ]
    return _cut("knowledge_base", found, limit)


async def _connectors(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> SearchGroup | None:
    if not principal.can(Permission.PROJECT_READ, organisation.slug):  # `listOrgConnectors`
        return None
    hidden = await hidden_from(session, principal, organisation.id, organisation.slug)  # ADR 0393
    rows = await session.execute(
        select(OrgConnector)
        .where(
            OrgConnector.org_id == organisation.id,
            OrgConnector.id.not_in(hidden),
            OrgConnector.name.icontains(needle, autoescape=True),
        )
        .order_by(OrgConnector.name)
        .limit(limit + 1)
    )
    return _cut(
        "connector",
        [
            SearchHit(kind="connector", key=c.name, title=c.name, detail=f"{c.kind} · {c.type}")
            for c in rows.scalars()
        ],
        limit,
    )


async def _members(
    session: AsyncSession, principal: Principal, organisation: Organization, needle: str, limit: int
) -> SearchGroup | None:
    """Who reads the organisation's members as a whole (`listMembers` without `?project=`): one hit per
    person, never a machine account."""
    if not principal.can(Permission.MEMBER_READ, organisation.slug):
        return None
    rows = await session.execute(
        select(User.id, User.email, User.display_name)
        .where(
            User.id.in_(select(Membership.user_id).where(Membership.org_id == organisation.id)),
            User.is_service.is_(False),
            or_(
                User.email.icontains(needle, autoescape=True),
                User.display_name.icontains(needle, autoescape=True),
            ),
        )
        .order_by(User.email)
        .limit(limit + 1)
    )
    return _cut(
        "member",
        [
            SearchHit(kind="member", key=user_id, title=name or email, detail=email)
            for user_id, email, name in rows.all()
        ],
        limit,
    )


Reader = Callable[[AsyncSession, Principal, Organization, str, int], Awaitable[SearchGroup | None]]

#: The kinds in the order the console shows them.
READERS: tuple[Reader, ...] = (
    _projects,
    _work_items,
    _artifacts,
    _agents,
    _assistants,
    _workflows,
    _skills,
    _knowledge_bases,
    _connectors,
    _members,
)


async def search(
    session: AsyncSession, principal: Principal, organisation: Organization, q: str, limit: int
) -> SearchResults:
    """Every kind the caller may read whose names contain `q`, each cut to `limit`; an empty query finds
    nothing."""
    needle = q.strip()
    if not needle:
        return SearchResults(q=q)
    groups = [
        group for read in READERS if (group := await read(session, principal, organisation, needle, limit))
    ]
    return SearchResults(q=q, groups=groups)
