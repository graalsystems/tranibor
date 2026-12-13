"""What the tests of a person's principals in an external knowledge index share (S93-03, S93-09): the
organisation's id, a user by e-mail, and a connected account (with the connector it belongs to) written in the
platform scope."""

from __future__ import annotations

from typing import Any


async def org_id() -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str(
            (
                await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
            ).scalar_one()
        )


async def user(email: str) -> Any:
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = (await session.execute(select(User).where(User.email == email))).scalar_one()
        session.expunge(found)
        return found


async def connected(
    email: str, connector: str, subject: str | None, *, url: str, name: str | None = None
) -> None:
    from tranibor_api.db.models import ConnectedAccount, OrgConnector
    from tranibor_api.db.session import session_scope

    organisation = await org_id()
    person = await user(email)
    async with session_scope(orgs="*") as session:
        session.add(
            OrgConnector(
                org_id=organisation, name=connector, kind="mcp", type="mcp", config={"url": url}, status="ok"
            )
        )
        await session.flush()
        session.add(
            ConnectedAccount(
                org_id=organisation,
                user_id=person.id,
                connector=connector,
                # gitleaks:allow
                secret_ref="store:x",
                subject=subject,
            )
        )
