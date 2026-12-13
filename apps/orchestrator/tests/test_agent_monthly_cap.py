"""An agent at 100 % of its monthly cap is suspended and its new runs are refused; Slack hears of the
50, 80 and 100 % alerts, once each (S27-09)."""

from __future__ import annotations

import pytest
from temporalio.exceptions import ApplicationError
from tranibor_testkit.orchestrator import project_notices, with_an_organisation_destination

from .conftest import Fixture
from .kits.registry_agent import agent_stage_plan, install_agent


async def _with_cap(setup: Fixture, monthly: float, run_usd: float | None = 0.5) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AgentVersion
    from tranibor_api.db.session import session_scope

    await install_agent(setup)
    async with session_scope() as session:
        version = (await session.execute(select(AgentVersion))).scalars().one()
        spec = dict(version.spec)
        spec["budget"] = {"run_usd": run_usd, "monthly_usd": monthly}
        version.spec = spec


async def _spend_as_agent(setup: Fixture, usd: float, n: int) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.costs import record_cost

    async with session_scope() as session:
        run = Run(
            id=f"r-month-{n}",
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            stage_role="implement",
            status="done",
            agent_slug="coordinateur",
            agent_version=1,
        )
        session.add(run)
        await session.flush()
        await record_cost(
            session,
            project_id=setup.project_id,
            work_item_id=setup.work_item_id,
            run_id=run.id,
            provider="p",
            model="m",
            backend=None,
            stage_role="implement",
            size=None,
            tokens_in=1,
            tokens_out=1,
            tokens_cached=0,
            cost_usd=usd,
            fx_rate=0.9,
        )


async def _tell(setup: Fixture) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.base import project_bundle
    from tranibor_orchestrator.activities.outcome import _tell_of_agent_alerts

    async with session_scope() as session:
        bundle = await project_bundle(session, setup.project_id)
        await _tell_of_agent_alerts(session, bundle)


async def test_three_alerts_are_queued_the_agent_is_suspended_and_its_runs_are_refused(
    setup: Fixture,
) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _with_cap(setup, 10.0)
    await with_an_organisation_destination()
    for n, amount in enumerate((5.5, 2.6, 2.0)):  # 5.5, 8.1, 10.1 of 10
        await _spend_as_agent(setup, amount, n)
        await _tell(setup)
    await _tell(setup)  # nothing new: nothing is sent again
    notices = await project_notices(None)
    titles = [notice.payload["title"] for notice in notices]
    assert len(titles) == 3, titles
    assert ["50 %" in titles[0], "80 %" in titles[1], "100 %" in titles[2]] == [True] * 3
    assert notices[-1].payload["severity"] == "error"

    with pytest.raises(ApplicationError) as refused:
        await prepare_stage(agent_stage_plan(setup, agent="coordinateur"))
    assert refused.value.non_retryable
    assert "suspended" in str(refused.value)


async def test_an_alert_without_a_destination_is_shown_by_no_project(setup: Fixture) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import BudgetAlert
    from tranibor_api.db.session import session_scope

    async def announced() -> list[bool]:
        async with session_scope() as session:
            return [
                row.notified_at is not None for row in (await session.execute(select(BudgetAlert))).scalars()
            ]

    await _with_cap(setup, 10.0)
    await _spend_as_agent(setup, 6.0, 0)
    await _tell(setup)
    assert await announced() == [False]
    assert [n.status for n in await project_notices(None)] == ["unrouted"]
    assert await project_notices(setup.project_id) == []


async def test_the_key_is_minted_at_what_is_left_of_the_monthly_cap(setup: Fixture) -> None:
    """A run cannot overshoot the cap: its key is at most what the month still allows."""
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _with_cap(setup, 10.0, run_usd=None)
    await _spend_as_agent(setup, 9.7, 0)  # 97 %: not suspended yet
    entry = (await prepare_stage(agent_stage_plan(setup, agent="coordinateur")))["stage_input"]
    assert entry["budget"]["usd"] == pytest.approx(0.3, abs=1e-6), entry["budget"]
