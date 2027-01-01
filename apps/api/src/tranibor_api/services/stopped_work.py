# SPDX-License-Identifier: Apache-2.0
"""Telling the person concerned that their work item stopped on an error and waits to be restarted."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.domain import TRIAL_STATE
from tranibor_core.restricted import is_marked

from ..db.models import Organization, Project, User, WorkItem
from ..db.session import in_platform_scope
from ..logging import get_logger
from ..tenant_host import org_base_url
from . import personal_notices
from .offered_by_default import only_by_default
from .spaces import owner_of

log = get_logger("tranibor.stopped_work")

#: The initiators that name a person by their address (`services/initiator.py`).
_BY_ADDRESS = ("person", "mcp")


async def _concerned(session: AsyncSession, project: Project, item: WorkItem) -> User | None:
    """Who holds the work item, else the person who started it, else whoever the project's rule offered it to
    (ADR 0403), else the owner of its space."""
    async with in_platform_scope(session):
        if item.responsible_user_id and not only_by_default(item):
            return await session.get(User, item.responsible_user_id)
        kind, _, subject = (item.initiated_by or "").partition(":")
        if kind in _BY_ADDRESS and subject:
            starter = await personal_notices.member_by_address(session, project.org_id, subject)
            if starter is not None or not item.responsible_user_id:
                return starter
        if item.responsible_user_id:
            return await session.get(User, item.responsible_user_id)
        owner = owner_of(project)
        return await session.get(User, owner) if owner else None


async def tell_the_work_stopped(session: AsyncSession, *, project: Project, item: WorkItem, run: str) -> None:
    """Queue the notice of this stop (`run`: the interpreter's run that died). Never raises: recording the
    failure matters more than telling it."""
    if item.state == TRIAL_STATE or item.created_by == "eval":
        return
    try:
        who = await _concerned(session, project, item)
        if who is None:
            log.info("notice.no_addressee", work_item=item.id, kind=personal_notices.WORK_STOPPED)
            return
        organisation = await session.get(Organization, project.org_id)
        base = await org_base_url(organisation.slug if organisation is not None else None)
        await personal_notices.queue(
            session,
            org_id=project.org_id,
            user_id=who.id,
            kind=personal_notices.WORK_STOPPED,
            reference=f"{item.id}:{run}",
            payload=personal_notices.stopped_work_of(
                url=f"{base}/p/{project.slug}/items/{item.id}",
                tracker_key=item.tracker_key,
                work_item_id=item.id,
                marked=is_marked(item),
            ),
        )
    except Exception as error:
        log.warning("notice.queue_failed", kind=personal_notices.WORK_STOPPED, error=type(error).__name__)
