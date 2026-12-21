# SPDX-License-Identifier: Apache-2.0
"""The discussions about a project are summed for its readers, never shown to them (S105-11, ADR 0348 §11).

A discussion's lines are held in its owner's space, which nobody else reads (ADR 0134's restrictive policy on
`projects`, which every project-keyed table inherits). The project's report sums them in the platform scope:
a reader of the project who is not the discussion's owner gets the amount and the count, and still reads none
of the lines nor the discussion. Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from .conftest import login, without_postgres

pytestmark = without_postgres


async def _scene() -> dict[str, str]:
    """Organisation `a`, its `billing-api` project, Ann's space and her discussion about `billing-api`, with
    two lines; a discussion of hers about the organisation, with one."""
    from tranibor_api.db.models import (
        AgentSessionRecord,
        CostLedger,
        Membership,
        Organization,
        Project,
        User,
    )
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        ann = User(oidc_sub="dev|ann", email="ann@a.test", display_name="Ann")
        session.add_all([org, ann])
        await session.flush()
        session.add(Membership(org_id=org.id, user_id=ann.id, role="contributor"))
        project = Project(
            org_id=org.id, slug="billing-api", name="Billing", status="active",
            config={"slug": "billing-api", "org": "a"},
        )  # fmt: skip
        space = Project(
            org_id=org.id, slug="ann-space", name="Ann", status="active", config={"slug": "ann-space"},
            kind="personal", owner_user_id=ann.id,
        )  # fmt: skip
        session.add_all([project, space])
        await session.flush()
        about, elsewhere = (
            AgentSessionRecord(
                org_id=org.id,
                project_id=space.id,
                agent_slug="helper",
                agent_version=1,
                user_id=ann.id,
                kind="conversation",
                title=title,
                expires_at=utcnow() + timedelta(hours=1),
                scope_kind=kind,
                scope_ref=ref,
            )
            for title, kind, ref in (
                ("Supplier late payments", "project", project.id),
                ("Holidays", "organisation", None),
            )
        )
        session.add_all([about, elsewhere])
        await session.flush()
        for record, cost in ((about, 0.25), (about, 0.5), (elsewhere, 4.0)):
            session.add(
                CostLedger(
                    project_id=space.id,
                    session_id=record.id,
                    user_id=ann.id,
                    ts=utcnow(),
                    kind="model",
                    cost_usd=cost,
                    subject_project_id=project.id if record is about else None,
                )
            )
        return {"org": org.id, "project": project.id, "space": space.id, "ann": ann.id, "about": about.id}


async def test_a_reader_of_the_project_gets_the_aggregate_and_reads_none_of_the_lines(pg_app: Any) -> None:
    from tranibor_api.db.models import AgentSessionRecord, CostLedger, Membership, User
    from tranibor_api.db.session import name_the_user, session_scope

    scene = await _scene()
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "mia@a.test")  # a member of `a` (OIDC_DEFAULT_ORG=a), not the discussion's owner
        async with session_scope(orgs="*") as session:
            mia = (await session.execute(select(User).where(User.email == "mia@a.test"))).scalar_one()
            membership = (
                await session.execute(select(Membership).where(Membership.user_id == mia.id))
            ).scalar_one()
            membership.role = "project_owner"  # who maintains the project
            mia_id = mia.id
        report = await client.get(f"/api/v1/projects/{scene['project']}/costs")
        assert report.status_code == 200, report.text
        body = report.json()
        assert body["discussions_about"] == {"spent_usd": 0.75, "count": 1}
        assert "Supplier" not in report.text and "title" not in report.text
        assert body["rows"] == []
        # Ann's space is not Mia's to read: the space's report does not exist for her.
        assert (await client.get(f"/api/v1/projects/{scene['space']}/costs")).status_code == 404

    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, mia_id)
        lines = select(CostLedger.id).where(CostLedger.subject_project_id == scene["project"])
        assert (await session.execute(lines)).scalars().all() == []
        assert await session.get(AgentSessionRecord, scene["about"]) is None
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, scene["ann"])
        lines = select(CostLedger.cost_usd).where(CostLedger.subject_project_id == scene["project"])
        assert sorted((await session.execute(lines)).scalars().all()) == [0.25, 0.5]
