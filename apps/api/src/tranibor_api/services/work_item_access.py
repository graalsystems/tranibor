# SPDX-License-Identifier: Apache-2.0
"""Who reads a work item and what is under it, in one place (S95-11): the question of every route that serves
its artifacts, and of whoever shares one of them with people who do not read it (ADR 0295 §14).

`readable_item` is that question: the work item exists, the caller reads every restricted base of its mark
(`knowledge.marked`, ADR 0114), and holds `project:read` on its project. It answers 404 for the first two and
403 for the last, as the routes of a work item always did: `routers/workitems.py` calls it, and so does
`services.shared_outputs`, so that nobody shares what they could not have opened a moment earlier.

`marks` is the other half, asked on behalf of people who do NOT read the work item: whether it is marked
now. It is read at the platform scope, because the work item may be in a personal space, whose rows the
database shows to their owner only; it answers yes or no by id and nothing else of the work item.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.restricted import SOURCE_PREFIX

from ..db.models import KnowledgeBase, Organization, Project, WorkItem
from ..db.session import in_platform_scope
from ..errors import ApiError, forbidden, not_found
from ..knowledge.marked import require_readable
from ..rbac import Permission, Principal
from .spaces import capabilities, owner_of


async def load(session: AsyncSession, item_id: str, principal: Principal) -> tuple[WorkItem, Project]:
    """The work item and its project; a work item whose content the caller may not read (ADR 0114)
    does not exist for them, whatever they then ask of it. The project's role is checked apart."""
    item = await session.get(WorkItem, item_id)
    if item is None:
        item = (
            await session.execute(select(WorkItem).where(WorkItem.tracker_key == item_id).limit(1))
        ).scalar_one_or_none()
    if item is None:
        raise not_found("Work item", item_id)
    project = await session.get(Project, item.project_id)
    if project is None:
        raise not_found("Project", item.project_id)
    if not capabilities(project).members and owner_of(project) != principal.user_id:
        # A space's work item is its owner's: nobody else holds a role there (ADR 0348 §4), so it does not
        # exist for them, on every backend as under row-level security.
        raise not_found("Work item", item_id)
    await require_readable(session, principal, item, project.org_id)
    return item, project


async def readable_item(session: AsyncSession, principal: Principal, item_id: str) -> WorkItem:
    """The work item, for a caller who reads it NOW: 404 when it does not exist or its mark closes it to
    them, 403 when they hold no role that reads its project."""
    item, project = await load(session, item_id, principal)
    organisation = await session.get(Organization, project.org_id)
    if organisation is None or not principal.can(Permission.PROJECT_READ, organisation.slug, project.slug):
        raise forbidden()
    return item


async def hold_for_a_copy(session: AsyncSession, item_id: str) -> None:
    """Holds the work item's row until the transaction ends, against its erasure and nothing else (FOR KEY
    SHARE: the work item goes on, and so do other copies). Asked before what will be copied is read, so that
    an erasure under way is waited for and what it took, the work item's row or its outputs, is not found.

    The order is this row, then the head of the copy, everywhere (`person_artifacts.lock_head` asks for both):
    a head written twice in one transaction has its foreign key checked again, which takes this very lock."""
    await hold_for_copies(session, [item_id])


async def hold_for_copies(session: AsyncSession, item_ids: Iterable[str]) -> None:
    """`hold_for_a_copy` for several work items, in the order `hold_for_erasure` takes them."""
    wanted = sorted(set(item_ids))
    if wanted:
        await session.execute(
            select(WorkItem.id)
            .where(WorkItem.id.in_(wanted))
            .order_by(WorkItem.id)
            .with_for_update(read=True, key_share=True)
        )


async def hold_for_erasure(session: AsyncSession, item_ids: Iterable[str]) -> None:
    """Holds these work items until the transaction ends, for whoever erases what was copied from them: the
    copies being made, shared or published are waited for, and no other starts. In the platform scope, which
    the caller set."""
    wanted = sorted(set(item_ids))
    if wanted:
        await session.execute(
            select(WorkItem.id).where(WorkItem.id.in_(wanted)).order_by(WorkItem.id).with_for_update()
        )


async def reads_now(session: AsyncSession, principal: Principal, item_id: str) -> WorkItem | None:
    """`readable_item` for a caller that goes on without it: the work item, or `None` for any refusal."""
    try:
        return await readable_item(session, principal, item_id)
    except ApiError:
        return None


async def marks(session: AsyncSession, item_ids: Iterable[str]) -> dict[str, bool]:
    """Whether each work item is marked by a restricted base now (ADR 0114), by id; one that does not exist
    is absent. The mark alone, whoever asks: it opens nothing, and closes what was shared from it."""
    wanted = sorted(set(item_ids))
    if not wanted:
        return {}
    async with in_platform_scope(session):
        rows = await session.execute(
            select(WorkItem.id, WorkItem.restricted_knowledge).where(WorkItem.id.in_(wanted))
        )
        return {item_id: bool(mark) for item_id, mark in rows.tuples()}


async def bases_of_the_mark(session: AsyncSession, item: WorkItem) -> list[str]:
    """The restricted bases the work item is marked with, by the name a person reads, for a caller who reads
    it; a base that no longer exists is its slug."""
    slugs = sorted(item.restricted_knowledge or [])
    project = await session.get(Project, item.project_id) if slugs else None
    if project is None:
        return slugs
    rows = await session.execute(
        select(KnowledgeBase.slug, KnowledgeBase.name).where(
            KnowledgeBase.org_id == project.org_id, KnowledgeBase.slug.in_(slugs)
        )
    )
    names = {slug: name for slug, name in rows.tuples()}  # noqa: C416 - a result has `keys()`
    return [names.get(slug) or slug.removeprefix(SOURCE_PREFIX) for slug in slugs]
