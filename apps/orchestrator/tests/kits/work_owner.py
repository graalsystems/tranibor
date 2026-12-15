"""Who holds a work item, and whether the organisation lets subscriptions into its projects."""

from __future__ import annotations

from sqlalchemy import select
from tranibor_api.db.models import Membership, Project, WorkItem

from ..conftest import Fixture


async def holds(item_id: str, user_id: str, state: str = "accepted") -> None:
    """The person, a contributor of the organisation, holds the item as the gestures of S89-76 leave it."""
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        known = (
            await session.execute(
                select(Membership.id).where(
                    Membership.user_id == user_id, Membership.org_id == project.org_id
                )
            )
        ).first()
        if known is None:
            session.add(Membership(user_id=user_id, org_id=project.org_id, role="contributor"))
        item.responsible_user_id, item.responsible_state = user_id, state
        item.responsible_since, item.responsible_source = utcnow(), "claim"


async def switch_project_subscriptions(setup: Fixture, on: bool | str | None) -> None:
    """The organisation's switch `project_subscriptions` (ADR 0248 §6): on, off, or absent (off)."""
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        org = await session.get(Organization, project.org_id)
        assert org is not None
        settings = {
            key: value for key, value in (org.settings or {}).items() if key != "project_subscriptions"
        }
        if on is not None:
            settings["project_subscriptions"] = on
        org.settings = settings
