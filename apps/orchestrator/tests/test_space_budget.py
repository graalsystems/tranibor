"""A stage in a member's space reserves under the organisation's space policy (S105-05, ADR 0348 §6).

The monthly cap per person is a rung of the reservation (ADR 0047): the cap, minus every line of the space
this month, minus its open keys. The cap of one run is another, on the work item. A space's owner outside the
policy's audience reserves nothing, and the refusal says why. A team project gets none of these rungs.
"""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import Fixture
from .test_budget_reservation import _plan, spend

pytestmark = pytest.mark.asyncio


async def _a_space(setup: Fixture, **policy: Any) -> None:
    """The fixture's project becomes a member's space, under the organisation's space policy `policy`. Its
    owner is a member of the organisation: a former member's space is frozen and spends nothing (S105-09)."""
    from tranibor_api.db.models import Membership, OrgSpacePolicy, Project, User
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        owner = User(email="owner@northwind.dev", display_name="Owner", groups=[])
        session.add(owner)
        await session.flush()
        project.kind, project.owner_user_id = "personal", owner.id
        session.add(Membership(org_id=project.org_id, user_id=owner.id, role="contributor"))
        session.add(OrgSpacePolicy(org_id=project.org_id, **policy))


async def test_a_stage_is_refused_once_the_person_s_month_is_spent_across_the_space(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _a_space(setup, month_cap_usd=1.0)
    await spend(setup, 0.6, work_item=False)  # a discussion's turn, another automation's run
    await spend(setup, 0.4, work_item=False, kind="tool")
    refused: dict[str, Any] = await prepare_stage(_plan(setup))
    assert refused["refused"]["reason"] == "budget" and "space_month" in refused["refused"]["detail"]
    assert not setup.adapters.gateway.keys


async def test_a_stage_reserves_no_more_than_what_is_left_of_the_month_or_the_run_cap(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _a_space(setup, month_cap_usd=1.0, run_cap_usd=0.5)
    await spend(setup, 0.7, work_item=False)
    prepared = await prepare_stage(_plan(setup))
    assert prepared["stage_input"]["budget"]["usd"] == pytest.approx(0.3), "bound by the month's 0.30 left"


async def test_the_cap_of_one_run_bounds_the_stage(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _a_space(setup, run_cap_usd=0.25)
    prepared = await prepare_stage(_plan(setup))
    assert prepared["stage_input"]["budget"]["usd"] == pytest.approx(0.25)


async def test_a_space_s_owner_outside_the_audience_starts_no_stage(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _a_space(setup, audience_groups=["finance"])
    refused: dict[str, Any] = await prepare_stage(_plan(setup))
    assert refused["refused"]["reason"] == "budget"
    assert "space policy" in refused["refused"]["detail"] and "audience" in refused["refused"]["detail"]
    assert not setup.adapters.gateway.keys


async def test_a_team_project_gets_no_space_rung(setup: Fixture) -> None:
    from tranibor_api.db.models import OrgSpacePolicy, Project
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.stage import prepare_stage

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        session.add(OrgSpacePolicy(org_id=project.org_id, month_cap_usd=0.0, audience_groups=[]))
    prepared = await prepare_stage(_plan(setup))
    assert "refused" not in prepared and prepared["stage_input"]["budget"]["usd"] > 0
