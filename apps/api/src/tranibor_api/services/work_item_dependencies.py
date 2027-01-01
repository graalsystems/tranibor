# SPDX-License-Identifier: Apache-2.0
"""What a work item waits for (ADR 0308 §1): the one writer of `work_item_dependencies`, and its reading.

A work item waits for work items of its own project, or of another project of its organisation that whoever
names them may read (ADR 0390 §2), by key or by id: at creation (`WorkItemCreate.blocked_by`) and by `PATCH
/work-items/{id}` (`blocked_by` replaces the list). The internal tracker's `link(a, b, "blocks")`
(`TrackerDependencies`), which nobody is behind, stays within its project. An unknown work item, one of a
project the caller may not read (the two answer alike), the work item itself and a cycle are refused with 422
before anything is written. A page of work items reads its blockers in one query (#2285).

A blocked work item does not start (ADR 0308 §2): a start or a resume asked while one of its blockers is open
is refused and remembered (`remember_start`), and `release_dependents` makes it once the last blocker closes
as done, or drops it and tells the work item's responsible person when a blocker ends otherwise.

A finding's work item waits for the open work item it was found in (ADR 0308 §8, `hold_for_origin`): its start
is the platform's, made once that work item closes, whatever its end.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from tranibor_adapters.errors import AdapterError
from tranibor_contracts import Control, EventType
from tranibor_core import utcnow
from tranibor_core.restricted import RESTRICTED_TITLE, is_marked

from ..audit import record
from ..db.models import Project, WorkItem, WorkItemDependency
from ..db.session import ALL_ORGS, in_platform_scope, session_scope
from ..errors import ApiError, unprocessable
from ..rbac import Permission, Principal
from ..schemas.tickets import WorkItemBlocker
from .confidential import unfiltered
from .events import persist_event
from .offered_by_default import only_by_default
from .spaces import listed

#: What the waiting work item's readers see for the title of a blocker of another project (ADR 0390 §2): they
#: may not be that project's readers. Its key and its project are named: the work item says what it waits for.
OTHER_PROJECT_TITLE = "A work item of another project"

#: Who wrote a dependency the internal tracker's `link` recorded: no person is behind an adapter call.
BY_TRACKER = "tracker:internal"


def project_order(key: str) -> tuple[int, str]:
    """The project's order of a key (`PROJ-12` before `PROJ-100`): its number, then the key itself."""
    suffix = key.rsplit("-", 1)[-1]
    return (int(suffix) if suffix.isdigit() else 2**62, key)


async def resolve_blockers(
    session: AsyncSession,
    project: Project,
    refs: Iterable[str],
    *,
    reader: Principal | None = None,
    item: WorkItem | None = None,
) -> list[WorkItem]:
    """The work items `refs` name, by key or by id, each once, in the order given: in `project` first, then
    among those `item` waits for already, then in the organisation's other projects `reader` may read.

    A reference that names none of them is 422: an unknown one and one of a project the caller may not read
    answer the same, so nothing is told of a work item they may not see. So is a key that two other projects
    hold. Without a `reader`, the project's own only."""
    wanted = list(dict.fromkeys(ref.strip() for ref in refs if ref.strip()))
    if not wanted:
        return []
    named = or_(WorkItem.id.in_(wanted), WorkItem.tracker_key.in_(wanted))
    own = (await session.execute(select(WorkItem).where(WorkItem.project_id == project.id, named))).scalars()
    by_ref = _by_ref(own)
    if item is not None and any(ref not in by_ref for ref in wanted):
        # Kept by whoever changes the rest of the list, even when they may not read its project.
        present = select(WorkItemDependency.blocked_by_id).where(WorkItemDependency.work_item_id == item.id)
        kept = (await session.execute(select(WorkItem).where(WorkItem.id.in_(present), named))).scalars()
        by_ref = {**_by_ref(kept), **by_ref}
    missing = [ref for ref in wanted if ref not in by_ref]
    if missing and reader is not None:
        by_ref = {**await _of_other_projects(session, project, missing, reader), **by_ref}
    unknown = [ref for ref in wanted if ref not in by_ref]
    if unknown:
        listed = ", ".join(f"`{ref}`" for ref in unknown)
        raise unprocessable(
            f"{listed} names no work item of the project `{project.slug}`, nor of another project of the "
            "organisation that you can read (a confidential project's and a personal space's are waited for "
            "only within them): a work item waits for work items named by key or by id"
        )
    return list({row.id: row for row in (by_ref[ref] for ref in wanted)}.values())


def _by_ref(rows: Iterable[WorkItem]) -> dict[str, WorkItem]:
    found = list(rows)
    return {**{row.tracker_key: row for row in found}, **{row.id: row for row in found}}


async def _of_other_projects(
    session: AsyncSession, project: Project, refs: Sequence[str], reader: Principal
) -> dict[str, WorkItem]:
    """The work items `refs` name in the organisation's other projects `reader` may read. A person's own space
    (ADR 0348) and a confidential project (ADR 0372) are left out, even for who reads them: everyone who reads
    the waiting work item would read the key."""
    rows = (
        await session.execute(
            select(WorkItem, Project.slug)
            .join(Project, Project.id == WorkItem.project_id)
            .where(
                Project.org_id == project.org_id,
                Project.id != project.id,
                listed(),
                Project.confidential.is_(False),
                or_(WorkItem.id.in_(refs), WorkItem.tracker_key.in_(refs)),
            )
        )
    ).tuples()
    org = await _org_slug(session, project)
    readable = [(row, slug) for row, slug in rows if reader.can(Permission.PROJECT_READ, org, slug)]
    holders: dict[str, list[str]] = {}
    for row, slug in readable:
        holders.setdefault(row.tracker_key, []).append(slug)
    for ref in refs:
        if len(slugs := sorted(holders.get(ref, []))) > 1:
            raise unprocessable(
                f"`{ref}` names a work item in several projects ({', '.join(slugs)}): name it by its id"
            )
    return _by_ref(row for row, _ in readable)


async def _edges(session: AsyncSession, start: Iterable[str]) -> dict[str, set[str]]:
    """What the work items `start` wait for, and what those wait for in turn, whatever their project: each
    waiting work item's id to the ids it waits for. One query for each step of the longest chain."""
    edges: dict[str, set[str]] = {}
    frontier = set(start)
    while frontier:
        edges.update({waiting: set() for waiting in frontier})
        for waiting, blocking in await session.execute(
            select(WorkItemDependency.work_item_id, WorkItemDependency.blocked_by_id).where(
                WorkItemDependency.work_item_id.in_(frontier)
            )
        ):
            edges[str(waiting)].add(str(blocking))
        frontier = {blocking for waiting in frontier for blocking in edges[waiting]} - edges.keys()
    return edges


def _path_back(edges: dict[str, set[str]], start: str, goal: str) -> list[str] | None:
    """A chain of waits from `start` to `goal` (both included), or `None` when `start` never waits on it."""
    trail: dict[str, str | None] = {start: None}
    frontier = [start]
    while frontier:
        current = frontier.pop()
        if current == goal:
            path = [current]
            while (previous := trail[path[-1]]) is not None:
                path.append(previous)
            return path[::-1]
        for following in sorted(edges.get(current, ())):
            if following not in trail:
                trail[following] = current
                frontier.append(following)
    return None


async def _refuse_cycles(
    session: AsyncSession,
    project: Project,
    item: WorkItem,
    blockers: Sequence[WorkItem],
    reader: Principal | None = None,
) -> None:
    """422 when `item` would wait for itself, directly or through the work items it would wait for. The chain
    is named, but for its work items in a project `reader` may not read."""
    if any(blocker.id == item.id for blocker in blockers):
        raise unprocessable(f"{item.tracker_key} cannot wait for itself")
    edges = await _edges(session, [blocker.id for blocker in blockers])
    edges.pop(item.id, None)  # its own list is the one being replaced
    for blocker in blockers:
        path = _path_back(edges, blocker.id, item.id)
        if path is None:
            continue
        keys = await _shown_keys(session, project, path, reader)
        chain = " → ".join(keys.get(step, "a work item of another project") for step in path)
        raise unprocessable(
            f"{item.tracker_key} cannot wait for {blocker.tracker_key}: {blocker.tracker_key} already waits "
            f"for {item.tracker_key} ({chain}), and neither could ever start"
        )


async def _shown_keys(
    session: AsyncSession, project: Project, ids: Sequence[str], reader: Principal | None
) -> dict[str, str]:
    """The keys of the work items `ids` that `reader` may be told: the project's, and those of a project they
    may read."""
    org = await _org_slug(session, project)
    rows = await session.execute(
        select(WorkItem.id, WorkItem.tracker_key, Project.id, Project.slug)
        .join(Project, Project.id == WorkItem.project_id)
        .where(WorkItem.id.in_(ids))
    )
    return {
        item_id: key
        for item_id, key, project_id, slug in rows.tuples()
        if project_id == project.id or (reader is not None and reader.can(Permission.PROJECT_READ, org, slug))
    }


async def set_blockers(
    session: AsyncSession, project: Project, item: WorkItem, refs: Iterable[str], *, principal: Principal
) -> list[WorkItem]:
    """Replaces what `item` waits for with the work items `refs` name (`[]` clears it), as `principal`;
    returns them.

    Refused with 422, and nothing changed, for a reference `principal` may not name (`resolve_blockers`), the
    item itself or a cycle. A pair already there keeps its row, its date and its author."""
    blockers = await resolve_blockers(session, project, refs, reader=principal, item=item)
    await _refuse_cycles(session, project, item, blockers, principal)
    wanted = {blocker.id for blocker in blockers}
    await session.execute(
        delete(WorkItemDependency).where(
            WorkItemDependency.work_item_id == item.id, WorkItemDependency.blocked_by_id.not_in(wanted)
        )
    )
    kept = set(
        (
            await session.execute(
                select(WorkItemDependency.blocked_by_id).where(WorkItemDependency.work_item_id == item.id)
            )
        )
        .scalars()
        .all()
    )
    for blocker in blockers:
        if blocker.id not in kept:
            session.add(
                WorkItemDependency(
                    project_id=project.id,
                    work_item_id=item.id,
                    blocked_by_id=blocker.id,
                    created_by=principal.email,
                )
            )
    await session.flush()
    return blockers


async def add_blocker(
    session: AsyncSession, project: Project, item: WorkItem, blocker: WorkItem, *, by: str | None
) -> bool:
    """`item` waits for `blocker` too, both of `project`: what the platform writes by itself stays within a
    project. `False` when it already did (a replayed link writes nothing twice)."""
    if blocker.project_id != project.id or item.project_id != project.id:
        raise unprocessable("this link is made between work items of one project only")
    present = (
        await session.execute(
            select(WorkItemDependency.id).where(
                WorkItemDependency.work_item_id == item.id, WorkItemDependency.blocked_by_id == blocker.id
            )
        )
    ).scalar_one_or_none()
    if present is not None:
        return False
    await _refuse_cycles(session, project, item, [blocker])
    session.add(
        WorkItemDependency(
            project_id=project.id, work_item_id=item.id, blocked_by_id=blocker.id, created_by=by
        )
    )
    await session.flush()
    return True


def _shown_title(blocker: WorkItem) -> str:
    """A blocker's title as any reader of the waiting work item may see it: a marked work item whose title an
    agent wrote (a fan-out child's, a finding's) shows the neutral title, as a list entry does (ADR 0114)."""
    agent_written = (blocker.initiated_by or "").partition(":")[0] in ("work_item", "finding")
    return RESTRICTED_TITLE if blocker.restricted_knowledge and agent_written else blocker.title


async def blockers_of(session: AsyncSession, items: Sequence[WorkItem]) -> dict[str, list[WorkItemBlocker]]:
    """What each of a page's work items waits for, in one query for the page: its project's in the project's
    order, then the other projects'. One of another project shows its key and its project, never its title."""
    homes = {item.id: item.project_id for item in items}
    if not homes:
        return {}
    rows = await session.execute(
        select(WorkItemDependency.work_item_id, WorkItem, Project.slug)
        .join(WorkItem, WorkItem.id == WorkItemDependency.blocked_by_id)
        .join(Project, Project.id == WorkItem.project_id)
        .where(WorkItemDependency.work_item_id.in_(homes))
    )
    found: dict[str, list[tuple[bool, WorkItemBlocker]]] = {}
    for waiting, blocker, slug in rows.tuples():
        elsewhere = blocker.project_id != homes[str(waiting)]
        shown = WorkItemBlocker(
            id=blocker.id,
            tracker_key=blocker.tracker_key,
            project_slug=slug,
            title=OTHER_PROJECT_TITLE if elsewhere else _shown_title(blocker),
            closed=blocker.closed_at is not None,
        )
        found.setdefault(str(waiting), []).append((elsewhere, shown))
    return {
        waiting: [
            shown
            for _, shown in sorted(
                blockers,
                key=lambda b: (b[0], b[1].project_slug if b[0] else "", project_order(b[1].tracker_key)),
            )
        ]
        for waiting, blockers in found.items()
    }


class TrackerDependencies:
    """What the internal tracker's `link(a, b, "blocks")` records through (ADR 0308 §1): `a` blocks `b`, so
    `b` waits for `a`, both keys of the project it was built for. In a session of its own, committed at once:
    the link is a tracker write, which an activity makes after its own commit."""

    def __init__(self, project_id: str) -> None:
        self.project_id = project_id

    async def blocks(self, blocking: str, blocked: str) -> None:
        async with session_scope(orgs=ALL_ORGS) as session:
            project = await session.get(Project, self.project_id)
            if project is None:
                raise ValueError(f"unknown project: {self.project_id}")
            try:
                (blocker,) = await resolve_blockers(session, project, [blocking])
                (item,) = await resolve_blockers(session, project, [blocked])
                await add_blocker(session, project, item, blocker, by=BY_TRACKER)
            except ApiError as refused:
                # The caller is a tracker's: it is told as an adapter is, with the same words.
                raise AdapterError(refused.detail) from refused


# ───────────────────────── a start that waits for its blockers (ADR 0308 §2) ─────────────────────────

#: The gestures a blocked work item refuses, and remembers: start it (`mark_agent_ready`, or `start: true` at
#: birth) and resume it.
START: Final = "mark_agent_ready"
RESUME: Final = "resume"
#: The only end of a blocker that releases a start: done. Declined or cancelled starts nothing.
DONE: Final = "success"
#: What a work item's timeline is told of a start that waits: asked, then started, resumed or dropped.
ASKED, STARTED, RESUMED, DROPPED = "asked", "started", "resumed", "dropped"
#: Why a start was dropped when its blocker's project was erased or kept to its members.
OUT_OF_REACH: Final = "out_of_reach"
#: Who asked a start the platform remembered by itself (`hold_for_origin`): no person is behind it.
BY_PLATFORM: Final = "platform"


async def open_blockers(session: AsyncSession, item: WorkItem) -> list[WorkItem]:
    """The work items `item` waits for that are still open: its project's in the project's order, then the
    other projects'."""
    rows = (
        (
            await session.execute(
                select(WorkItem)
                .join(WorkItemDependency, WorkItemDependency.blocked_by_id == WorkItem.id)
                .where(WorkItemDependency.work_item_id == item.id, WorkItem.closed_at.is_(None))
            )
        )
        .scalars()
        .all()
    )
    return sorted(rows, key=lambda row: (row.project_id != item.project_id, project_order(row.tracker_key)))


def blocked_detail(item: WorkItem, blockers: Sequence[WorkItem], action: str) -> str:
    """The words of a refused start: what it waits for, what happens next, and how to go past it."""
    keys = ", ".join(blocker.tracker_key for blocker in blockers)
    verb = "resumes" if action == RESUME else "starts"
    return (
        f"{item.tracker_key} waits for {keys}, still open: it {verb} by itself once they are done, as you. "
        "Send `force: true` to go past them now."
    )


async def remember_start(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem,
    action: str,
    blockers: Sequence[WorkItem],
) -> None:
    """The start (or resume) `principal` asked while `item` is blocked, kept to be made once it is unblocked;
    audited `workitem.start_when_unblocked` and written on its timeline. Asked again, it is the latest
    asker's."""
    item.start_when_unblocked = {
        "action": action,
        "user_id": principal.user_id,
        "email": principal.email,
        "at": utcnow().isoformat(),
    }
    if item.temporal_wf_id is None:
        # Never the catch-up's to start (ADR 0201 §7): only its blockers' end, or a person.
        item.start_held = True
    keys = [blocker.tracker_key for blocker in blockers]
    await record(
        session,
        principal,
        "workitem.start_when_unblocked",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        asked=action,
        blocked_by=keys,
    )
    await persist_event(
        session,
        EventType.WORKITEM_START_WHEN_UNBLOCKED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=item.tracker_key,
        step=ASKED,
        action=action,
        by=principal.email,
        blocked_by=keys,
    )


async def hold_for_origin(
    session: AsyncSession, project: Project, item: WorkItem, origin: WorkItem, *, by: str
) -> bool:
    """`item`, a finding's work item just filed, waits for `origin`, the work item it was found in, while
    `origin` is open (ADR 0308 §8): its start is held and remembered as the platform's, and made once `origin`
    closes. `False`, and nothing written, when `origin` is closed or of another project.

    A finding often points at code that only `origin`'s branch holds: started at once, the finding's agents
    read a main where that code is not, and ask a person where to read it (2026-12-18)."""
    if origin.closed_at is not None or origin.project_id != project.id or origin.id == item.id:
        return False
    await add_blocker(session, project, item, origin, by=by)
    item.start_when_unblocked = {"action": START, "by": BY_PLATFORM, "at": utcnow().isoformat()}
    if item.temporal_wf_id is None:
        item.start_held = True
    await persist_event(
        session,
        EventType.WORKITEM_START_WHEN_UNBLOCKED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=item.tracker_key,
        step=ASKED,
        action=START,
        by=BY_PLATFORM,
        blocked_by=[origin.tracker_key],
    )
    return True


async def record_forced(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem,
    action: str,
    blockers: Sequence[WorkItem],
) -> None:
    """A start (or resume) made past open blockers with `force`: audited `workitem.force`, and any start that
    waited for them is dropped, since it is made now."""
    item.start_when_unblocked = None
    await record(
        session,
        principal,
        "workitem.force",
        org_id=project.org_id,
        target_type="work_item",
        target_id=item.id,
        asked=action,
        blocked_by=[blocker.tracker_key for blocker in blockers],
    )


async def detach_from_other_projects(session: AsyncSession, project: Project) -> int:
    """No work item of another project waits for one of `project` any more: the project is about to be erased,
    or kept to its members (ADR 0372), and a key of it would stay on work items its members alone may not
    read. A start that waited for one still open is dropped and its responsible person told, as when a blocker
    is cancelled: nothing would be left to make it. Returns how many waits were removed.

    It reaches every project, whoever asks, and names none of them to the caller."""
    waiting, blocking = aliased(WorkItem), aliased(WorkItem)
    async with in_platform_scope(session), unfiltered(session):
        rows = (
            await session.execute(
                select(WorkItemDependency.id, waiting, blocking, Project)
                .join(waiting, waiting.id == WorkItemDependency.work_item_id)
                .join(blocking, blocking.id == WorkItemDependency.blocked_by_id)
                .join(Project, Project.id == waiting.project_id)
                .where(blocking.project_id == project.id, waiting.project_id != project.id)
                .order_by(WorkItemDependency.id)
            )
        ).tuples()
        found = list(rows)
        for _, item, blocker, home in found:
            asked = dict(item.start_when_unblocked or {})
            if not asked or blocker.closed_at is not None or item.closed_at is not None:
                continue
            item.start_when_unblocked = None
            await _tell_dropped(session, home, item, blocker, asked)
            action, email = str(asked.get("action") or START), str(asked.get("email") or "")
            await _said(session, home, item, DROPPED, action, email, blocker, "", reason=OUT_OF_REACH)
        await session.execute(
            delete(WorkItemDependency).where(WorkItemDependency.id.in_([row[0] for row in found]))
        )
        await session.flush()
    return len(found)


@dataclass
class Released:
    """What the platform makes once a blocker closed (`release_dependents`), for the caller to send to
    Temporal: interpreters to start (`{id, input, org_id}`) and resumes to deliver (`{id, control,
    org_id}`)."""

    starts: list[dict[str, Any]] = field(default_factory=list)
    resumes: list[dict[str, Any]] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.starts or self.resumes)


async def release_dependents(session: AsyncSession, blocker: WorkItem, outcome: str) -> Released:
    """`blocker` closed with `outcome`: each work item that waits for it with a start asked
    (`start_when_unblocked`) is started or resumed once its last blocker is closed and this one is done, as
    the person who asked (audited under them, said on its timeline). A blocker that ends otherwise drops the
    start and tells the waiting work item's responsible person, or the asker when nobody holds it (ADR 0246).
    A start the platform asked (`hold_for_origin`) is made whatever the blocker's end: it only came after it.

    Idempotent: what it releases or drops loses its `start_when_unblocked` in the caller's transaction, and a
    replay finds nothing to do. The Temporal side is the caller's, before it commits."""
    from ..knowledge.on_behalf import principal_in_org
    from ..temporal import interpreter_id

    released = Released()
    await session.flush()  # the blocker's own close is read by the queries below
    waiting = (
        (
            await session.execute(
                select(WorkItem)
                .join(WorkItemDependency, WorkItemDependency.work_item_id == WorkItem.id)
                .where(
                    WorkItemDependency.blocked_by_id == blocker.id,
                    WorkItem.closed_at.is_(None),
                    WorkItem.start_when_unblocked.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for item in waiting:
        asked = dict(item.start_when_unblocked or {})
        if not asked:  # the JSON `null` a column may hold
            continue
        project = await session.get(Project, item.project_id)
        if project is None:
            continue
        action = str(asked.get("action") or START)
        email = str(asked.get("email") or "")
        by_platform = asked.get("by") == BY_PLATFORM
        if outcome != DONE and not by_platform:
            item.start_when_unblocked = None
            await _tell_dropped(session, project, item, blocker, asked)
            await _said(session, project, item, DROPPED, action, email, blocker, outcome)
            continue
        if await open_blockers(session, item):
            continue  # another one is still open: the last to close releases it
        principal = await principal_in_org(session, project.org_id, email) if email else None
        if not by_platform and (
            principal is None
            or not principal.can(Permission.ITEM_CONTROL, await _org_slug(session, project), project.slug)
        ):
            # The person who asked may no longer control it: nothing is made in their name.
            item.start_when_unblocked = None
            await _said(
                session, project, item, DROPPED, action, email, blocker, outcome, reason="no_longer_allowed"
            )
            continue
        item.start_when_unblocked = None
        by = principal.email if principal is not None else BY_PLATFORM
        workflow_id = interpreter_id(project.slug, item.tracker_key)
        if action == RESUME and item.temporal_wf_id is not None:
            item.paused = False
            control = Control(action="resume", reason=f"{blocker.tracker_key} is done", by=by)
            released.resumes.append(
                {"id": workflow_id, "control": control.model_dump(mode="json"), "org_id": project.org_id}
            )
            step = RESUMED
        else:
            item.start_held = False
            item.temporal_wf_id = workflow_id
            released.starts.append(
                {
                    "id": workflow_id,
                    "input": {
                        "project_id": project.id,
                        "project_slug": project.slug,
                        "work_item_id": item.id,
                        "tracker_key": item.tracker_key,
                    },
                    "org_id": project.org_id,
                }
            )
            step = STARTED
        await record(
            session,
            principal,
            f"workitem.{RESUME if step == RESUMED else START}",
            org_id=project.org_id,
            target_type="work_item",
            target_id=item.id,
            reason=f"unblocked: {blocker.tracker_key} is done"
            if outcome == DONE
            else f"{blocker.tracker_key} ended",
            by_platform=True,
        )
        await _said(session, project, item, step, action, by, blocker, outcome)
    return released


async def _org_slug(session: AsyncSession, project: Project) -> str:
    from ..db.models import Organization

    organisation = await session.get(Organization, project.org_id)
    return organisation.slug if organisation is not None else ""


async def _said(  # noqa: PLR0913 - the facts of one timeline line
    session: AsyncSession,
    project: Project,
    item: WorkItem,
    step: str,
    action: str,
    by: str,
    blocker: WorkItem,
    outcome: str,
    *,
    reason: str | None = None,
) -> None:
    extra = {"reason": reason} if reason else {}
    await persist_event(
        session,
        EventType.WORKITEM_START_WHEN_UNBLOCKED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=item.tracker_key,
        step=step,
        action=action,
        by=by,
        blocker=blocker.tracker_key,
        outcome=outcome,
        **extra,
    )


async def _tell_dropped(
    session: AsyncSession, project: Project, item: WorkItem, blocker: WorkItem, asked: dict[str, Any]
) -> bool:
    """The waiting work item's responsible person is told its start will not happen by itself (ADR 0246); the
    person who asked when nobody holds it. Never raises: a notice never fails the close."""
    from ..db.models import Organization
    from ..tenant_host import org_base_url
    from . import personal_notices

    held = item.responsible_user_id
    # Whoever asked for the start comes before someone the project's rule named and who took nothing on.
    user_id = (asked.get("user_id") or held) if only_by_default(item) else (held or asked.get("user_id"))
    if not user_id:
        return False
    organisation = await session.get(Organization, project.org_id)
    base = await org_base_url(organisation.slug if organisation is not None else None)
    payload = personal_notices.payload_of(
        personal_notices.DEPENDENCY_ABANDONED,
        project_slug=project.slug,
        tracker_key=item.tracker_key,
        url=f"{base}/p/{project.slug}/items/{item.id}",
        marked=is_marked(item),
    )
    return await personal_notices.queue(
        session,
        org_id=project.org_id,
        user_id=str(user_id),
        kind=personal_notices.DEPENDENCY_ABANDONED,
        reference=f"{item.id}:{blocker.id}",
        payload=payload,
    )
