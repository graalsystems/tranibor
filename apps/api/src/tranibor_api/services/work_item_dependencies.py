# SPDX-License-Identifier: Apache-2.0
"""What a work item waits for (ADR 0308 §1): the one writer of `work_item_dependencies`, and its reading.

A work item waits for work items of its own project, named by key or by id: at creation
(`WorkItemCreate.blocked_by`), by `PATCH /work-items/{id}` (`blocked_by` replaces the list), and through the
internal tracker's `link(a, b, "blocks")` (`TrackerDependencies`). Another project's work item, an unknown
one, the work item itself and a cycle are refused with 422 before anything is written. A page of work items
reads its blockers in one query (#2285).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.errors import AdapterError
from tranibor_core.restricted import RESTRICTED_TITLE

from ..db.models import Project, WorkItem, WorkItemDependency
from ..db.session import ALL_ORGS, session_scope
from ..errors import ApiError, unprocessable
from ..schemas.tickets import WorkItemBlocker

#: Who wrote a dependency the internal tracker's `link` recorded: no person is behind an adapter call.
BY_TRACKER = "tracker:internal"


def project_order(key: str) -> tuple[int, str]:
    """The project's order of a key (`PROJ-12` before `PROJ-100`): its number, then the key itself."""
    suffix = key.rsplit("-", 1)[-1]
    return (int(suffix) if suffix.isdigit() else 2**62, key)


async def resolve_blockers(session: AsyncSession, project: Project, refs: Iterable[str]) -> list[WorkItem]:
    """The work items `refs` name in `project`, by key or by id, each once, in the order given.

    A reference that names no work item of the project is 422: an unknown one and another project's read
    the same, so nothing is told of a work item the caller may not see."""
    wanted = list(dict.fromkeys(ref.strip() for ref in refs if ref.strip()))
    if not wanted:
        return []
    rows = (
        (
            await session.execute(
                select(WorkItem).where(
                    WorkItem.project_id == project.id,
                    or_(WorkItem.id.in_(wanted), WorkItem.tracker_key.in_(wanted)),
                )
            )
        )
        .scalars()
        .all()
    )
    by_ref = {**{row.tracker_key: row for row in rows}, **{row.id: row for row in rows}}
    unknown = [ref for ref in wanted if ref not in by_ref]
    if unknown:
        named = ", ".join(f"`{ref}`" for ref in unknown)
        raise unprocessable(
            f"{named} names no work item of the project `{project.slug}`: a work item waits only for work "
            "items of its own project, by key or by id"
        )
    return list({row.id: row for row in (by_ref[ref] for ref in wanted)}.values())


async def _edges(session: AsyncSession, project_id: str) -> dict[str, set[str]]:
    """The project's dependencies: each waiting work item's id to the ids it waits for."""
    edges: dict[str, set[str]] = {}
    for waiting, blocking in await session.execute(
        select(WorkItemDependency.work_item_id, WorkItemDependency.blocked_by_id).where(
            WorkItemDependency.project_id == project_id
        )
    ):
        edges.setdefault(str(waiting), set()).add(str(blocking))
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
    session: AsyncSession, project: Project, item: WorkItem, blockers: Sequence[WorkItem]
) -> None:
    """422 when `item` would wait for itself, directly or through the work items it would wait for."""
    if any(blocker.id == item.id for blocker in blockers):
        raise unprocessable(f"{item.tracker_key} cannot wait for itself")
    edges = await _edges(session, project.id)
    edges.pop(item.id, None)  # its own list is the one being replaced
    for blocker in blockers:
        path = _path_back(edges, blocker.id, item.id)
        if path is None:
            continue
        keys = dict(
            (
                await session.execute(select(WorkItem.id, WorkItem.tracker_key).where(WorkItem.id.in_(path)))
            ).all()
        )
        chain = " → ".join(keys.get(step, step) for step in path)
        raise unprocessable(
            f"{item.tracker_key} cannot wait for {blocker.tracker_key}: {blocker.tracker_key} already waits "
            f"for {item.tracker_key} ({chain}), and neither could ever start"
        )


async def set_blockers(
    session: AsyncSession, project: Project, item: WorkItem, refs: Iterable[str], *, by: str | None
) -> list[WorkItem]:
    """Replaces what `item` waits for with the work items `refs` name (`[]` clears it); returns them.

    Refused with 422, and nothing changed, for a reference outside the project, the item itself or a
    cycle. A pair already there keeps its row, its date and its author."""
    blockers = await resolve_blockers(session, project, refs)
    await _refuse_cycles(session, project, item, blockers)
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
                    project_id=project.id, work_item_id=item.id, blocked_by_id=blocker.id, created_by=by
                )
            )
    await session.flush()
    return blockers


async def add_blocker(
    session: AsyncSession, project: Project, item: WorkItem, blocker: WorkItem, *, by: str | None
) -> bool:
    """`item` waits for `blocker` too; `False` when it already did (a replayed link writes nothing twice)."""
    if blocker.project_id != project.id or item.project_id != project.id:
        raise unprocessable("a work item waits only for work items of its own project")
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
    """What each of a page's work items waits for, in the project's order, in one query for the page."""
    ids = [item.id for item in items]
    if not ids:
        return {}
    rows = await session.execute(
        select(WorkItemDependency.work_item_id, WorkItem)
        .join(WorkItem, WorkItem.id == WorkItemDependency.blocked_by_id)
        .where(WorkItemDependency.work_item_id.in_(ids))
    )
    found: dict[str, list[WorkItemBlocker]] = {}
    for waiting, blocker in rows.tuples():
        found.setdefault(str(waiting), []).append(
            WorkItemBlocker(
                id=blocker.id,
                tracker_key=blocker.tracker_key,
                title=_shown_title(blocker),
                closed=blocker.closed_at is not None,
            )
        )
    return {
        waiting: sorted(blockers, key=lambda b: project_order(b.tracker_key))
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
