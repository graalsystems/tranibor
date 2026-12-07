"""The poll's birth offers the item to its forge assignee with a proven link (S89-78, ADR 0247 §7-8).

A webhook lost, the catch-up files the ticket: the tracker adapter's `assignee_ids` and `assignee_forge`
name the assignee, and a member's VERIFIED linked account of that instance is offered the item, never given
it. A declared link offers nothing.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from tranibor_core.domain import ForgeInstance
from tranibor_orchestrator.activities import tracker as tracker_activities

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

GITHUB = ForgeInstance(provider="github", base_url="https://github.com")


async def _member_linked(project_id: str, email: str, external_id: str, *, verified: bool) -> str:
    from tranibor_api.db.models import LinkedAccount, Membership, Project, User
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, project_id)
        assert project is not None
        user = User(email=email, display_name=email.split("@", maxsplit=1)[0])
        session.add(user)
        await session.flush()
        session.add(Membership(user_id=user.id, org_id=project.org_id, role="contributor"))
        session.add(
            LinkedAccount(
                org_id=project.org_id,
                user_id=user.id,
                provider="github",
                base_url="https://github.com",
                external_id=external_id,
                login=email.split("@", maxsplit=1)[0],
                verified=verified,
            )
        )
        return str(user.id)


async def test_the_poll_offers_the_item_to_the_proven_assignee_only(setup: Fixture) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    dev = await _member_linked(setup.project_id, "dev@northwind.dev", "583231", verified=True)
    await _member_linked(setup.project_id, "ops@northwind.dev", "777", verified=False)
    fake = setup.adapters.tracker
    proven = fake.seed("Refunds are late", labels=["agent-ready"])
    declared = fake.seed("Invoices are late", labels=["agent-ready"])
    fake.items[proven] = fake.items[proven].model_copy(
        update={"assignees": ["devon"], "assignee_ids": ["583231"], "assignee_forge": GITHUB}
    )
    fake.items[declared] = fake.items[declared].model_copy(
        update={"assignees": ["opsy"], "assignee_ids": ["777"], "assignee_forge": GITHUB}
    )

    result = await tracker_activities.reconcile_tracker({"project_slug": setup.project_slug})

    assert {proven, declared} <= set(result["created"]), result
    async with session_scope() as session:
        rows = {
            row.tracker_key: (row.responsible_user_id, row.responsible_state, row.responsible_source)
            for row in (
                await session.execute(select(WorkItem).where(WorkItem.tracker_key.in_([proven, declared])))
            ).scalars()
        }
    assert rows[proven] == (dev, "offered", "tracker"), "offered, never accepted"
    assert rows[declared] == (None, None, None), "a declared link offers nothing"
