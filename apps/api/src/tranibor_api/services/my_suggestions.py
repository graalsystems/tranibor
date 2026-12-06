# SPDX-License-Identifier: Apache-2.0
"""The questions Ask proposes, computed from what the person can see and what waits for them (S63-57).

No model is called here, and nothing is read that the person may not read: a project is listed by the
console's
own rule (`PROJECT_READ`, personal spaces never), a work item only once `readable_ids` says its content is
theirs, a knowledge base only when `visible_to` and not hidden from Ask. Each suggestion is a key and its
parameters (`schemas.ask_home`); the client writes the sentence in the person's language. At most `SHOWN`.

About everything: what waits for the person, the project that moved most lately, a ticket that waits for
them, a base they can search. About a project: what is stuck (a request that waited more than `STUCK_DAYS`),
what changed, the decisions that wait, a status update. About a ticket: why it waits, what the last step
produced, a summary, similar tickets.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import (
    HumanRequest,
    KnowledgeBase,
    Organization,
    Project,
    WorkItem,
)
from ..errors import ApiError, not_found
from ..knowledge.access import is_personal, visible_to
from ..knowledge.marked import readable_ids
from ..rbac import Permission, Principal
from ..schemas.ask_home import Suggestion, SuggestionList
from .conversation_scope import resolve_scope, scope_from_about
from .my_waiting import waiting_for
from .organisations import organisation_by_slug
from .personal_spaces import listed

#: How many suggestions at most.
SHOWN = 4
#: A request that has waited longer than this makes "What's stuck?" worth asking.
STUCK_DAYS = 3
#: How far back "changed this week" looks, and which project moved lately.
WEEK = timedelta(days=7)


async def _readable_projects(
    session: AsyncSession, principal: Principal, orgs: list[str]
) -> list[tuple[Project, str]]:
    """The projects of `orgs` the person reads, most recently updated first, with the organisation's slug."""
    rows = (
        await session.execute(
            select(Project, Organization.slug)
            .join(Organization, Organization.id == Project.org_id)
            .where(Organization.slug.in_(orgs), listed())
            .order_by(Project.updated_at.desc(), Project.id)
            .limit(200)
        )
    ).all()
    return [(p, o) for p, o in rows if principal.can(Permission.PROJECT_READ, o, p.slug)]


async def _readable_base_exists(session: AsyncSession, principal: Principal, orgs: list[str]) -> bool:
    """Whether the person reads a base Ask may search: the same rule as the assistant's own reach."""
    from .assistant_knowledge_bindings import _grants

    rows = (
        await session.execute(
            select(KnowledgeBase, Organization.slug)
            .join(Organization, Organization.id == KnowledgeBase.org_id)
            .where(
                Organization.slug.in_(orgs),
                KnowledgeBase.status == "active",
                KnowledgeBase.hidden_from_ask.is_(False),
                KnowledgeBase.serving_mode.in_(("index", "files")),
            )
            .limit(200)
        )
    ).all()
    bases = [(b, o) for b, o in rows if not is_personal(b)]
    if not bases:
        return False
    grants = await _grants(session, [b.id for b, _ in bases])
    return any(visible_to(principal, o, b, grants.get(b.id, [])) for b, o in bases)


async def _readable_items(
    session: AsyncSession, principal: Principal, items: list[WorkItem], org_id: str
) -> set[str]:
    return await readable_ids(session, principal, items, org_id) if items else set()


async def _about_everything(session: AsyncSession, principal: Principal, orgs: list[str]) -> list[Suggestion]:
    found: list[Suggestion] = []
    waiting = await waiting_for(session, principal, limit=50)
    mine = [w for w in waiting.items if w.where.org in orgs]
    if mine:
        found.append(Suggestion(key="waiting", params={"count": len(mine)}))
    projects = await _readable_projects(session, principal, orgs)
    since = datetime.now(UTC) - WEEK
    moved = next((p for p, _ in projects if _utc(p.updated_at) >= since), None)
    if moved is not None:
        found.append(Suggestion(key="project_changed", params={"project": moved.name}))
    keyed = next((w for w in mine if w.kind == "decision" and w.where.work_item_key), None)
    if keyed is not None:
        found.append(Suggestion(key="summarise_item", params={"key": str(keyed.where.work_item_key)}))
    if await _readable_base_exists(session, principal, orgs):
        found.append(Suggestion(key="find_in_documents"))
    if projects:
        found.append(Suggestion(key="changed_everywhere"))
    return found


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def _stuck(session: AsyncSession, principal: Principal, project: Project) -> tuple[int, int]:
    """`(stuck, waiting)`: the readable work items of the project whose request has waited more than
    `STUCK_DAYS`, and all of those that wait."""
    rows = (
        await session.execute(
            select(WorkItem, HumanRequest.requested_at)
            .join(HumanRequest, HumanRequest.work_item_id == WorkItem.id)
            .where(HumanRequest.project_id == project.id, HumanRequest.decided_at.is_(None))
            .limit(500)
        )
    ).all()
    seen = await _readable_items(session, principal, [item for item, _ in rows], project.org_id)
    limit = datetime.now(UTC) - timedelta(days=STUCK_DAYS)
    stuck = {i.id for i, at in rows if i.id in seen and _utc(at) < limit}
    return len(stuck), len({i.id for i, _ in rows if i.id in seen})


async def _about_project(session: AsyncSession, principal: Principal, project: Project) -> list[Suggestion]:
    stuck, waiting = await _stuck(session, principal, project)
    found: list[Suggestion] = []
    if stuck:
        found.append(Suggestion(key="stuck", params={"count": stuck}))
    found.append(Suggestion(key="changed_week"))
    if waiting:
        found.append(Suggestion(key="decisions_waiting"))
    found.append(Suggestion(key="status_update", params={"project": project.name}))
    return found


async def _about_item(session: AsyncSession, principal: Principal, item: WorkItem) -> list[Suggestion]:
    waits = (
        await session.execute(
            select(func.count())
            .select_from(HumanRequest)
            .where(HumanRequest.work_item_id == item.id, HumanRequest.decided_at.is_(None))
        )
    ).scalar_one()
    key = {"key": item.tracker_key}
    return [
        Suggestion(key="why_waiting", params=key) if waits else Suggestion(key="what_next"),
        Suggestion(key="last_step"),
        Suggestion(key="summarise_this", params=key),
        Suggestion(key="find_similar"),
    ]


async def suggestions_for(
    session: AsyncSession, principal: Principal, *, about: str | None = None, org: str | None = None
) -> SuggestionList:
    """The suggested questions for `about` (a work item's key or id, `org:project`; absent is everything)."""
    known = set(principal.org_roles) | {key.split("/", 1)[0] for key in principal.project_roles}
    orgs = [org] if org else sorted(known)
    if org and org not in known:
        raise not_found("Organisation", org)
    if not about:
        return SuggestionList(
            about="organisation", items=(await _about_everything(session, principal, orgs))[:SHOWN]
        )
    scope = scope_from_about(about)
    for slug in orgs:
        organisation = await organisation_by_slug(session, slug)
        try:
            kind, ref = await resolve_scope(session, principal, organisation, scope)
        except ApiError as error:
            if error.status_code != 404:
                raise
            continue
        if kind == "project":
            project = await session.get(Project, ref)
            assert project is not None
            return SuggestionList(
                about="project", items=(await _about_project(session, principal, project))[:SHOWN]
            )
        item = await session.get(WorkItem, ref)
        assert item is not None
        return SuggestionList(about="work_item", items=(await _about_item(session, principal, item))[:SHOWN])
    raise not_found("About", about)
