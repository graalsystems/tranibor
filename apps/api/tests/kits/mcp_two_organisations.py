"""Two organisations and the people in them, for the door's reader tests (S63-42, S63-43)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from ..conftest import login

ADMIN = "admin@northwind.dev"


@pytest.fixture
async def two_organisations(client: AsyncClient, admin: str, project: dict[str, Any]) -> dict[str, Any]:
    """A second organisation (the enterprise edition opens it) with a project; the admin reads both."""
    from tranibor_api import edition

    edition.declare(edition.ENTERPRISE)
    try:
        created = await client.post("/api/v1/orgs", json={"slug": "subsidiary", "name": "The subsidiary"})
        assert created.status_code == 201, created.text
        await login(client, ADMIN)
        other = await client.post(
            "/api/v1/orgs/subsidiary/projects",
            json={"slug": "ledger", "name": "Ledger", "config": {"slug": "ledger", "org": "subsidiary"}},
        )
        assert other.status_code == 201, other.text
        yield dict(other.json())
    finally:
        edition.reset()


async def _item(project_id: str, key: str, title: str, *, waiting: bool, marked: bool = False) -> str:
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        item = WorkItem(
            project_id=project_id,
            tracker_key=key,
            title=title,
            state="review",
            restricted_knowledge=["hr"] if marked else None,
        )
        session.add(item)
        await session.flush()
        if waiting:
            session.add(
                HumanRequest(
                    work_item_id=item.id,
                    project_id=project_id,
                    kind="approval",
                    payload={"question": "Merge?"},
                    requested_at=utcnow(),
                )
            )
        return item.id


async def _principal(email: str) -> Any:
    """The person as the chat will hold them: read in both organisations, as an organisation admin."""
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_contracts import Role

    async with session_scope() as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        return Principal(
            user_id=user.id,
            email=email,
            org_roles={"northwind": Role.ORG_ADMIN, "subsidiary": Role.ORG_ADMIN},
        )
