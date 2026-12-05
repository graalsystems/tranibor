"""Whoever ran a step on their own machine does not approve what it proposed (S89-84, ADR 0248 §9).

Outside a personal space, the owner of the personal outpost named by the proposing run's `executed_at`
counts as a proposer for separation of duties, beside whoever proposed and whoever owns the proposing agent.
The sole member of a personal installation keeps S89-11's rule (met alone, marked, freshly signed in).
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

ME = "admin@northwind.dev"
RUN = "NOTES-1-implement-1"


async def _ids() -> dict[str, str]:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        me = (await session.execute(select(User.id).where(User.email == ME))).scalar_one()
        return {"org": str(org), "me": str(me)}


async def _proposal(
    project: dict[str, Any], *, executed_at: str | None, owner: bool = True, separation: bool = True
) -> str:
    """An action an agent proposed from a run placed at `executed_at`; a named runner is the admin's."""
    from tranibor_api.db.models import Action, Outpost, Run, WorkItem
    from tranibor_api.db.session import session_scope

    ids = await _ids()
    async with session_scope(orgs="*") as session:
        outpost = Outpost(
            org_id=ids["org"],
            slug="personal-me",
            display_name="me",
            capabilities=["runs"],
            owner_user_id=ids["me"] if owner else None,
        )
        session.add(outpost)
        item = WorkItem(project_id=project["id"], tracker_key="NOTES-1", title="T", state="ready")
        session.add(item)
        await session.flush()
        place = executed_at.replace("{outpost}", outpost.id) if executed_at else None
        session.add(
            Run(
                id=RUN,
                work_item_id=item.id,
                project_id=project["id"],
                stage_role="implement",
                status="succeeded",
                executed_at=place,
            )
        )
        action = Action(
            org_id=ids["org"],
            project_id=project["id"],
            run_id=RUN,
            origin="agent",
            kind="entra.create_user",
            title="Create an account",
            params={},
            effects=[],
            proposed_by={"kind": "agent", "id": "agent:nobody", "via": "run"},
            approval={
                "approvers": [{"role": "project_owner", "min": 1}],
                "step_up_minutes": 10,
                "separation_of_duties": separation,
            },
            decisions=[],
            status="pending_approval",
        )
        session.add(action)
        await session.flush()
        return str(action.id)


async def _approve(client: AsyncClient, project: dict[str, Any], action_id: str) -> Any:
    return await client.post(
        f"/api/v1/projects/{project['id']}/actions/{action_id}/decision", json={"decision": "approve"}
    )


async def test_the_runner_owner_cannot_approve_what_their_runner_proposed(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    action = await _proposal(project, executed_at="outpost:{outpost}")
    refused = await _approve(client, project, action)
    assert refused.status_code == 422, refused.text
    assert "separation of duties" in refused.text and "runner" in refused.text


async def test_what_ran_on_the_platform_or_on_nobody_s_runner_is_approved_as_before(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    action = await _proposal(project, executed_at="platform")
    assert (await _approve(client, project, action)).status_code == 200


async def test_a_runner_that_is_an_organisation_outpost_names_no_person(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    action = await _proposal(project, executed_at="outpost:{outpost}", owner=False)
    assert (await _approve(client, project, action)).status_code == 200


async def test_a_rule_without_separation_of_duties_adds_nothing(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    action = await _proposal(project, executed_at="outpost:{outpost}", separation=False)
    assert (await _approve(client, project, action)).status_code == 200


async def test_a_personal_space_owner_still_decides_what_their_runner_proposed(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    action = await _proposal(project, executed_at="outpost:{outpost}")
    ids = await _ids()
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(Project)
            .where(Project.id == project["id"])
            .values(kind="personal", owner_user_id=ids["me"])
        )
    assert (await _approve(client, project, action)).status_code == 200


async def test_the_sole_member_of_a_personal_installation_meets_it_alone(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """S89-11's rule: the one person decides, the decision says that separation of duties was waived."""
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.personal_installation import record_posture

    action = await _proposal(project, executed_at="outpost:{outpost}")
    async with session_scope(orgs="*") as session:
        assert await record_posture(session, "personal", environment="personal") == "personal"
        others = (await session.execute(select(User.id).where(User.email != ME))).scalars().all()
        for other in others:
            for member in (
                await session.execute(select(Membership).where(Membership.user_id == other))
            ).scalars():
                await session.delete(member)
    decided = await _approve(client, project, action)
    if decided.status_code == 401:  # the development sign-in carries no authentication time here
        pytest.skip("the suite's session has no authentication time")
    assert decided.status_code == 200, decided.text
    assert decided.json()["decisions"][0]["rule_asked"] == ["separation_of_duties"]
