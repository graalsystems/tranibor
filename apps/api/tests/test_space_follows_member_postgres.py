"""Under PostgreSQL's row-level security, a removed member's space freezes and the retention erases it,
keeping its ledger lines in the organisation's report (S105-09, ADR 0348 §10).

A space is readable by its owner only (ADR 0134): the administrator who removes a member reads none of their
space, and the retention runs at the platform scope. Runs only against a real PostgreSQL
(`TRANIBOR_TEST_DATABASE_URL`).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from .conftest import login, without_postgres

pytestmark = without_postgres

ADA = "ada@a.test"


async def _ada_with_her_space() -> dict[str, str]:
    """Organisation `a`, Ada a member with a space, a run in it with a 1.50 USD line, a task subscription and
    an event rule switched on."""
    from tranibor_api.db.models import (
        CostLedger,
        EventRule,
        Membership,
        Organization,
        Project,
        User,
        WorkItem,
    )
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        session.add(org)
        await session.flush()
        user = User(email=ADA, display_name="Ada", groups=[])
        session.add(user)
        await session.flush()
        session.add(Membership(user_id=user.id, org_id=org.id, role="viewer"))
        space = Project(
            org_id=org.id,
            slug="personal-ada",
            name="Space",
            status="active",
            config={},
            kind="personal",
            owner_user_id=user.id,
        )
        session.add(space)
        await session.flush()
        item = WorkItem(project_id=space.id, tracker_key="ada#1", title="Secret", state="ready")
        session.add(item)
        session.add(EventRule(org_id=org.id, user_id=user.id, name="When I am mentioned", action="notify"))
        await session.flush()
        session.add(
            CostLedger(
                project_id=space.id,
                user_id=user.id,
                work_item_id=item.id,
                kind="model",
                cost_usd=1.5,
                ts=utcnow(),
            )
        )
        return {"org": org.id, "user": user.id, "space": space.id, "item": item.id}


async def test_a_removed_member_s_space_freezes_and_is_erased_with_its_ledger_kept(pg_app: Any) -> None:
    from tranibor_api.db.models import CostLedger, EventRule, Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.space_erasure import purge_frozen_spaces
    from tranibor_core import utcnow

    ids = await _ada_with_her_space()
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "admin@a.test")
        before = await client.get("/api/v1/orgs/a/costs", params={"group_by": "project"})
        assert before.json()["total"]["cost_usd"] == 1.5, before.text

        removed = await client.delete(f"/api/v1/orgs/a/members/{ids['user']}")
        assert removed.status_code == 204, removed.text
        frozen = await client.get("/api/v1/orgs/a/spaces", params={"state": "frozen"})
        assert [row["user"]["email"] for row in frozen.json()["items"]] == [ADA], frozen.text

        async with session_scope(orgs="*") as session:
            space = await session.get(Project, ids["space"])
            assert space is not None and space.frozen_at is not None, "frozen under the administrator's scope"
            assert list((await session.execute(select(EventRule.enabled))).scalars()) == [False]
            assert await purge_frozen_spaces(session, utcnow() + timedelta(days=29)) == 0
        async with session_scope(orgs="*") as session:
            assert await purge_frozen_spaces(session, utcnow() + timedelta(days=31)) == 1
        async with session_scope(orgs="*") as session:
            assert await session.get(Project, ids["space"]) is None
            assert await session.get(WorkItem, ids["item"]) is None
            (line,) = (await session.execute(select(CostLedger))).scalars().all()
            assert (line.project_id, line.org_id, line.cost_usd) == (None, ids["org"], 1.5)

        after = await client.get("/api/v1/orgs/a/costs", params={"group_by": "project"})
        assert after.json()["total"]["cost_usd"] == 1.5, after.text
