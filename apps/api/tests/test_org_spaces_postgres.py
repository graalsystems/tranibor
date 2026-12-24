"""Under PostgreSQL's row-level security, an administrator still sees what the members' spaces spend
(S105-06, ADR 0348 §7).

A space is readable by its owner only (ADR 0134): an administrator who owns neither space read none of their
lines, so the organisation's report left them out. The report and the list of spaces read them in the platform
scope, as sums. Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`).
"""

from __future__ import annotations

from typing import Any

from httpx import ASGITransport, AsyncClient

from .conftest import login, without_postgres

pytestmark = without_postgres

ADA, BOB = "ada@a.test", "bob@a.test"


async def _two_spaces() -> dict[str, str]:
    """Organisation `a`, two members each with a space and a line in it, and a team project with one."""
    from tranibor_api.db.models import CostLedger, Membership, Organization, Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        session.add(org)
        await session.flush()
        team = Project(org_id=org.id, slug="billing-api", name="Billing", status="active", config={})
        session.add(team)
        await session.flush()
        session.add(CostLedger(project_id=team.id, org_id=org.id, kind="model", cost_usd=4.0, ts=utcnow()))
        spaces: dict[str, str] = {}
        for email, usd in ((ADA, 1.5), (BOB, 2.0)):
            user = User(email=email, display_name=email.split("@")[0].title(), groups=[])
            session.add(user)
            await session.flush()
            session.add(Membership(user_id=user.id, org_id=org.id, role="viewer"))
            space = Project(
                org_id=org.id,
                slug=f"personal-{email.split('@')[0]}",
                name="Space",
                status="active",
                config={},
                kind="personal",
                owner_user_id=user.id,
            )
            session.add(space)
            await session.flush()
            item = WorkItem(project_id=space.id, tracker_key=f"{email}#1", title="Secret", state="ready")
            session.add(item)
            await session.flush()
            session.add(
                CostLedger(
                    project_id=space.id,
                    org_id=org.id,
                    user_id=user.id,
                    work_item_id=item.id,
                    kind="model",
                    cost_usd=usd,
                    ts=utcnow(),
                )
            )
            spaces[email] = space.id
    return spaces


async def test_an_administrator_who_owns_neither_space_sees_their_spend(pg_app: Any) -> None:
    await _two_spaces()
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "admin@a.test")
        by_project = await client.get("/api/v1/orgs/a/costs", params={"group_by": "project"})
        assert by_project.status_code == 200, by_project.text
        keys = {r["key"]: r["cost_usd"] for r in by_project.json()["rows"]}
        assert keys == {"billing-api": 4.0, "Spaces": 3.5}
        assert by_project.json()["total"]["cost_usd"] == 7.5

        by_person = (await client.get("/api/v1/orgs/a/costs", params={"group_by": "person"})).json()
        assert {r["key"]: r["cost_usd"] for r in by_person["rows"]} == {"—": 4.0, "Personal use": 3.5}

        csv = (await client.get("/api/v1/orgs/a/costs.csv", params={"group_by": "project"})).text
        assert "Spaces;3.500000" in csv

        listed = await client.get("/api/v1/orgs/a/spaces")
        assert listed.status_code == 200, listed.text
        rows = listed.json()["items"]
        # The administrator has their own space since S105-03 (made at sign-in), with nothing spent in it.
        assert [(r["user"]["email"], r["month_spent_usd"], r["state"]) for r in rows] == [
            (ADA, None, "active"),
            ("admin@a.test", 0.0, "active"),
            (BOB, None, "active"),
        ]
        assert "Secret" not in listed.text and "Secret" not in by_project.text
