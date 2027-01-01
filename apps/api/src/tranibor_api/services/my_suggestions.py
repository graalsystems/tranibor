# SPDX-License-Identifier: Apache-2.0
"""The questions Ask proposes, computed from what the person can see and what waits for them (S63-57).

No model is called here, and nothing is read that the person may not read: a project is listed by the
console's own rule (`PROJECT_READ`, personal spaces never), a work item only once `readable_ids` says its
content is theirs. An archived project is never named and offers nothing (S63-167). Each suggestion is a key
and its parameters (`schemas.ask_home`); the client writes the sentence in the person's language. At most
`SHOWN`.

About everything: what waits for the person, the work item that changed state most lately, a ticket that
waits for them, what changed across their projects. About a project: what is stuck (a request that waited
more than `STUCK_DAYS`), what changed, the decisions that wait, a status update. About a ticket: why it
waits, what the last step produced, a summary, similar tickets.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import EventType

from ..db.models import (
    Event,
    HumanRequest,
    Organization,
    Project,
    WorkItem,
)
from ..errors import ApiError, not_found
from ..knowledge.marked import readable_ids
from ..rbac import Permission, Principal
from ..schemas.ask_home import Suggestion, SuggestionList
from .conversation_scope import resolve_scope, scope_from_about
from .my_pending import READ_AHEAD
from .my_waiting import waiting_for
from .organisations import organisation_by_slug
from .spaces import listed

#: How many suggestions at most.
SHOWN = 4
#: A request that has waited longer than this makes "What's stuck?" worth asking.
STUCK_DAYS = 3
#: How far back a state change makes a work item one that moved.
WEEK = timedelta(days=7)
#: How many of the newest state changes are read at most to find one the person reads: the first few, then
#: a step at a time. Each row is a whole work item with its documents, and one is named.
MOVES_READ, MOVES_FIRST, MOVES_STEP = 200, 2, 50
#: How many waiting things are weighed: all that `waiting_for` reads, or what waits in an archived project
#: would hide the rest and the count would stop short of the one `/me/waiting` gives.
WAITING_READ = 4 * READ_AHEAD
#: The status of a project that was archived: it keeps everything and offers nothing.
ARCHIVED = "archived"


async def _readable_projects(
    session: AsyncSession, principal: Principal, orgs: list[str]
) -> list[tuple[Project, str]]:
    """The projects of `orgs` the person reads, archived ones left out, with the organisation's slug."""
    rows = (
        await session.execute(
            select(Project, Organization.slug)
            .join(Organization, Organization.id == Project.org_id)
            .where(Organization.slug.in_(orgs), listed(), Project.status != ARCHIVED)
            .order_by(Project.id.desc())
            .limit(200)
        )
    ).all()
    return [(p, o) for p, o in rows if principal.can(Permission.PROJECT_READ, o, p.slug)]


async def _archived(session: AsyncSession, orgs: list[str]) -> set[tuple[str, str]]:
    """`(organisation slug, project slug)` of the archived projects of `orgs`."""
    rows = await session.execute(
        select(Organization.slug, Project.slug)
        .join(Organization, Organization.id == Project.org_id)
        .where(Organization.slug.in_(orgs), Project.status == ARCHIVED)
    )
    return {(org, slug) for org, slug in rows.all()}


async def _moved_item(
    session: AsyncSession, principal: Principal, projects: list[tuple[Project, str]]
) -> tuple[WorkItem, Project] | None:
    """The work item of `projects` that changed state most lately, within `WEEK`, among those whose content
    the person reads. The history of states is the `state_changed` events, read by `ix_events_project_ts`
    and bounded by the window and `MOVES_READ`. The mark has no SQL clause: more are read only when the
    latest ones are marked."""
    by_id = {project.id: project for project, _ in projects}
    if not by_id:
        return None
    moves = (
        select(WorkItem)
        .join(Event, Event.work_item_id == WorkItem.id)
        .where(
            Event.project_id.in_(sorted(by_id)),
            Event.ts >= datetime.now(UTC) - WEEK,
            Event.type == EventType.WORKITEM_STATE_CHANGED,
        )
        .order_by(Event.ts.desc(), Event.id.desc())
    )
    offset, step = 0, MOVES_FIRST
    while offset < MOVES_READ:
        found = (await session.execute(moves.offset(offset).limit(step))).scalars().all()
        allowed: set[str] = set()
        for org_id in {by_id[item.project_id].org_id for item in found}:
            theirs = [item for item in found if by_id[item.project_id].org_id == org_id]
            allowed |= await _readable_items(session, principal, theirs, org_id)
        for item in found:
            if item.id in allowed:
                return item, by_id[item.project_id]
        if len(found) < step:
            break
        offset, step = offset + step, min(MOVES_STEP, MOVES_READ - offset - step)
    return None


async def _readable_items(
    session: AsyncSession, principal: Principal, items: list[WorkItem], org_id: str
) -> set[str]:
    return await readable_ids(session, principal, items, org_id) if items else set()


async def _about_everything(session: AsyncSession, principal: Principal, orgs: list[str]) -> list[Suggestion]:
    found: list[Suggestion] = []
    only = orgs[0] if len(orgs) == 1 else None
    waiting = await waiting_for(session, principal, org=only, limit=WAITING_READ)
    archived = await _archived(session, orgs)
    mine = [
        w
        for w in waiting.items
        if w.where.org in orgs and (w.where.org, w.where.project_slug) not in archived
    ]
    if mine:
        found.append(Suggestion(key="waiting", params={"count": len(mine)}))
    projects = await _readable_projects(session, principal, orgs)
    moved = await _moved_item(session, principal, projects)
    if moved is not None:
        item, project = moved
        found.append(Suggestion(key="item_moved", params={"key": item.tracker_key, "project": project.name}))
    named = moved[0].tracker_key if moved is not None else None
    keyed = next(
        (w for w in mine if w.kind == "decision" and w.where.work_item_key not in (None, named)), None
    )
    if keyed is not None:
        found.append(Suggestion(key="summarise_item", params={"key": str(keyed.where.work_item_key)}))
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
            items = [] if project.status == ARCHIVED else await _about_project(session, principal, project)
            return SuggestionList(about="project", items=items[:SHOWN])
        item = await session.get(WorkItem, ref)
        assert item is not None
        home = await session.get(Project, item.project_id)
        assert home is not None
        items = [] if home.status == ARCHIVED else await _about_item(session, principal, item)
        return SuggestionList(about="work_item", items=items[:SHOWN])
    raise not_found("About", about)
