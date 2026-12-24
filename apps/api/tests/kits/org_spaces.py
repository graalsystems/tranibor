"""Two members, their spaces and what they spent: shared by the spaces' and the cost report's tests."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

ADA, BOB = "ada@northwind.dev", "bob@northwind.dev"


async def space_of_member(email: str) -> tuple[str, str]:
    """The person's space (created on first use) and the person's id."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        space = await space_of(session, organisation, user)
        return space.id, user.id


async def spend(space_id: str, usd: float, *, user_id: str | None = None, **line: Any) -> None:
    """One model line in the ledger of a space or a project."""
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        session.add(
            CostLedger(project_id=space_id, user_id=user_id, kind="model", cost_usd=usd, ts=utcnow(), **line)
        )
