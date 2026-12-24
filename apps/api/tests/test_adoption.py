"""The organisation's use, as totals: people, never a name, and nothing about fewer than five of them."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_core import utcnow

pytestmark = pytest.mark.asyncio

PATH = "/api/v1/orgs/northwind/adoption"


async def _people(count: int, *, joined_days_ago: int = 0) -> list[str]:
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        assert organisation is not None
        ids = []
        for n in range(count):
            user = User(email=f"p{joined_days_ago}-{n}@northwind.example", display_name=f"P {n}")
            session.add(user)
            await session.flush()
            session.add(
                Membership(
                    org_id=organisation.id,
                    user_id=user.id,
                    role="contributor",
                    created_at=utcnow() - timedelta(days=joined_days_ago),
                )
            )
            ids.append(user.id)
        return ids


async def _gestures(people: list[str], *, days_ago: int = 0) -> None:
    from tranibor_api.db.models import AuditLog, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        assert organisation is not None
        for person in people:
            for _ in range(2):  # twice the same day: one person
                session.add(
                    AuditLog(
                        actor_id=person,
                        actor_kind="user",
                        org_id=organisation.id,
                        action="workitem.create",
                        ts=utcnow() - timedelta(days=days_ago),
                    )
                )


async def _ratings(people: list[str], rating: str) -> None:
    from tranibor_api.db.models import AgentSessionRecord, ConversationFeedback, Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        project = (await session.execute(select(Project))).scalars().first()
        assert organisation is not None and project is not None
        for person in people:
            record = AgentSessionRecord(
                org_id=organisation.id,
                project_id=project.id,
                agent_slug="helper",
                agent_version=1,
                user_id=person,
                expires_at=utcnow(),
            )
            session.add(record)
            await session.flush()
            session.add(
                ConversationFeedback(
                    org_id=organisation.id,
                    session_id=record.id,
                    user_id=person,
                    agent_slug="helper",
                    agent_version=1,
                    response_seq=1,
                    rating=rating,
                )
            )


async def test_five_people_are_counted_and_nobody_is_named(client: Any, project: dict[str, Any]) -> None:
    people = await _people(6)
    await _gestures(people)
    await _ratings(people, "up")
    await _ratings(people[:2], "down")
    answer = await client.get(PATH)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    month = body["months"][-1]
    # The administrator who set the project up acted too.
    assert month["active"] >= 6 and body["days"][-1]["active"] >= 6 and body["weeks"][-1]["active"] >= 6
    assert month["rated_up"] == 6
    assert month["rated_down"] is None, "two people: withheld, not zero"
    assert month["artifacts_made"] == 0
    for person in people:
        assert person not in answer.text
    assert "@" not in answer.text


async def test_a_figure_about_fewer_than_five_people_is_withheld(
    client: Any, project: dict[str, Any]
) -> None:
    await _gestures(await _people(3), days_ago=40)
    body = (await client.get(PATH)).json()
    # This month holds the administrator who set the project up, alone: withheld too.
    earlier = [m["active"] for m in body["months"][:-1]]
    assert earlier.count(None) == 1 and set(earlier) == {None, 0}
    assert [d["active"] for d in body["days"][:-1]] == [0] * 13


async def test_retention_follows_the_week_people_arrived(client: Any, project: dict[str, Any]) -> None:
    newcomers = await _people(10, joined_days_ago=21)
    await _gestures(newcomers, days_ago=21)
    await _gestures(newcomers[:5], days_ago=14)
    await _gestures(newcomers[:8], days_ago=7)
    cohort = (await client.get(PATH)).json()["cohorts"][0]
    assert cohort["arrived"] == 10
    # Week 1: five of ten. Week 2: eight, so two did not, a group too small to tell.
    assert cohort["returned"][:2] == [5, None]


async def test_the_totals_are_for_those_who_read_the_audit(
    client: Any, project: dict[str, Any], app: Any
) -> None:
    from .kits.human_actor import _member, _session

    await _member(client, "lea@northwind.dev", "contributor", [])
    lea = await _session(app, "lea@northwind.dev")
    try:
        assert (await lea.get(PATH)).status_code == 403
    finally:
        await lea.aclose()


async def test_artifacts_made_are_counted_without_their_titles(client: Any, project: dict[str, Any]) -> None:
    from tranibor_api.db.models import ArtifactHead, Organization
    from tranibor_api.db.session import session_scope

    people = await _people(5)
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        assert organisation is not None
        for person in people:
            session.add(
                ArtifactHead(
                    org_id=organisation.id, owner_user_id=person, origin="d1", name="plan", title="Salaries"
                )
            )
    answer = await client.get(PATH)
    assert answer.json()["months"][-1]["artifacts_made"] == 5
    assert "Salaries" not in answer.text
