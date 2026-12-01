"""S89-19 (ADR 0241 §3, §7): a run on its work owner's subscription reserves nothing, mints no key, reads no
spend, and is booked apart.

A run S89-18 placed on `credential: subscription` is the vendor's own CLI on the person's own sign-in, at
their own runner. The platform pays nothing for it and measures none of it:

- `prepare_stage` reserves nothing (no `reserved:<run>` row) and asks no USD cap, the work item's, the
  project's day, the organisation's month or the agent's day: none bounds a run that spends no money of the
  organisation's. Its `budget.usd` stays the stage's nominal figure the contract requires (`usd > 0`), and
  nothing reserves or mints from it;
- `start_run` mints no gateway key: the executor that offers it to the runner gets none, and the run's row
  names none;
- `book_spend` reads no spend at a gateway and prices nothing: it books one ledger line of kind
  `subscription`, at 0, unmeasured, with the provider and the model marked `(subscription)`;
- `max_turns` and `max_minutes` still bound it: the offer carries the minutes, the step the turns.

Each test runs its gateway control: the same step placed on the platform does reserve, mint, read or get
refused, so a probe that saw nothing is a probe that looks."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from temporalio.exceptions import ApplicationError

from .conftest import Fixture
from .kits.registry_agent import agent_stage_plan, install_agent
from .test_agent_monthly_cap import _spend_as_agent
from .test_budget_reservation import leave_on_ticket
from .test_budget_reservation_race import _org_month_cap, _project_day_cap
from .test_placement import PLAN, REQUIRED, _prepared, _reset, _run, _scene, _scene_policy, _start

#: The control: the same step, on the platform, on the organisation's gateway.
ON_THE_GATEWAY = {"placement": "never", "credential": ["gateway"]}


def _offered_on(setup: Fixture) -> Any:
    """The outpost executor as the project's, over a fake runs lane, recording what `start` was handed."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers

    class Recording(OutpostRunExecutor):
        def __init__(self) -> None:
            super().__init__(FakeRunOffers())
            self.specs: list[Any] = []

        async def start(self, spec: Any) -> Any:
            self.specs.append(spec)
            return await super().start(spec)

    executor = Recording()
    setup.adapters.executor = executor
    return executor


async def _key_rows(run_id: str) -> list[Any]:
    from tranibor_api.db.models import GatewayKeyRow
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list(
            (await session.execute(select(GatewayKeyRow).where(GatewayKeyRow.run_id == run_id)))
            .scalars()
            .all()
        )


async def _ledger(run_id: str) -> list[Any]:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list(
            (await session.execute(select(CostLedger).where(CostLedger.run_id == run_id))).scalars().all()
        )


async def _spent(setup: Fixture) -> dict[str, float]:
    """What every USD cap reads: the work item, the project's day, the organisation's month."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.budgets import (
        org_spent_since,
        project_spent_since,
        start_of_day,
        start_of_month,
        ticket_spent,
    )

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        return {
            "ticket": await ticket_spent(session, setup.work_item_id),
            "project_day": await project_spent_since(session, setup.project_id, start_of_day()),
            "org_month": await org_spent_since(session, project.org_id, start_of_month()),
        }


async def _stage_budget(setup: Fixture) -> Any:
    """The role's budget for the work item's size, before any cap: what a subscription run keeps, nominal."""
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.base import project_bundle

    async with session_scope() as session:
        engine = (await project_bundle(session, setup.project_id)).engine
    return engine.budget_for(PLAN["role"], "M", turns_factor=1.0)


async def test_no_key_is_minted_and_no_reservation_made(setup: Fixture) -> None:
    """Ada's run on her runner, on her subscription: `prepare_stage` writes no reservation, and `start_run`
    hands the outpost executor no key, mints none at the gateway and names none on the run (ADR 0241 §3)."""
    from tranibor_orchestrator.activities.run_key import reservation_id

    gateway = setup.adapters.gateway
    platform = setup.adapters.executor

    # The control: placed on the platform, the same step reserves its cap, then mints its key at the start.
    await _scene(setup, ada_runner="online", personal_runner=ON_THE_GATEWAY)
    control = await _prepared(setup)
    assert control.credential == "gateway"
    assert [row.key_id for row in await _key_rows(control.id)] == [reservation_id(control.id)]
    await _start(setup, control)
    assert len(gateway.keys) == 1, "the control's key is minted at the gateway"
    assert (await _run(control.id)).gateway_key_id in gateway.keys

    await _reset(setup)
    setup.adapters.executor = platform
    await _scene_policy(setup, REQUIRED)
    run = await _prepared(setup)
    assert (run.credential, run.executed_at.startswith("outpost:")) == ("subscription", True)
    assert await _key_rows(run.id) == [], "nothing is reserved for a subscription run"
    assert run.stage_input["budget"]["usd"] > 0, "the contract's nominal figure stays"

    executor = _offered_on(setup)
    keys_before = dict(gateway.keys)
    await _start(setup, run)

    [spec] = executor.specs
    assert spec.gateway_key is None, "the runner is handed no key"
    assert gateway.keys == keys_before, "no key is minted at the gateway"
    assert await _key_rows(run.id) == [], "no key row, no reservation row"
    started = await _run(run.id)
    assert started.gateway_key_id is None
    assert started.status in {"queued", "running"}, started.status
    [offer] = executor.offers.asked
    assert not any("KEY" in name for name in offer.env), offer.env


async def test_a_subscription_line_spares_the_project_day(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The work item's budget, the project's day and the organisation's month are spent. On the gateway the
    step is refused on budget; on Ada's subscription it is prepared, started, and booked as one line of kind
    `subscription` at 0, unmeasured, which none of those caps counts. No spend is read at the gateway and
    nothing is priced (ADR 0241 §7)."""
    from tranibor_orchestrator.activities import outcome
    from tranibor_orchestrator.activities.stage import collect_spend

    await _scene(setup, ada_runner="online", personal_runner=ON_THE_GATEWAY)
    await _project_day_cap(setup, 1.0)
    await _org_month_cap(setup, 1.0)
    await leave_on_ticket(setup, 0.0)

    # The control: on the gateway, nothing is left under any of the three caps.
    refused = await _prepare_plain(setup)
    assert refused["refused"]["reason"] == "budget", refused

    async def no_spend_read(*_: Any, **__: Any) -> Any:
        raise AssertionError("a subscription run's spend is read at no gateway")

    async def nothing_priced(*_: Any, **__: Any) -> Any:
        raise AssertionError("a subscription run's line is priced by nothing")

    monkeypatch.setattr(setup.adapters.gateway, "spend", no_spend_read)
    monkeypatch.setattr(outcome, "priced_spend", nothing_priced)
    await _scene_policy(setup, REQUIRED)
    before = await _spent(setup)

    run = await _prepared(setup)
    _offered_on(setup)
    await _start(setup, run)
    booked = await collect_spend({"project_id": setup.project_id, "run_id": run.id})
    await collect_spend({"project_id": setup.project_id, "run_id": run.id})  # counted once

    [line] = await _ledger(run.id)
    assert line.kind == "subscription"
    assert (line.cost_usd, line.cost_eur) == (0, 0)
    assert line.model == "claude-sonnet-5-5 (subscription)"
    assert line.provider == "anthropic"
    assert (line.tokens_in, line.tokens_out, line.tokens_cached, line.tokens_cache_write) == (0, 0, 0, 0)
    assert await _spent(setup) == before, "no USD cap counts the line"

    spent = await _run(run.id)
    assert spent.spend_collected and spent.cost_usd == 0
    assert spent.tokens["priced_by"] == "none" and spent.tokens["unmeasured"] is True, spent.tokens
    assert "requests" not in spent.tokens, "a subscription run's model calls are not counted: unknown"
    assert spent.tokens["runs"] == 1
    assert booked["cost_usd"] == 0 and booked["ticket_cost_usd"] == before["ticket"]
    item = await _work_item(setup)
    assert "requests" not in item.totals and item.totals["runs"] == 1, item.totals


async def test_turns_and_minutes_still_bound_it(setup: Fixture) -> None:
    """Ten cents are left on the work item. On the gateway the run's budget is those ten cents; on Ada's
    subscription it keeps the stage's nominal figure, which bounds nothing. Its turns and minutes are the
    step's, as the gateway run's are, and the offer carries the minutes to the runner (ADR 0241 §7)."""
    await _scene(setup, ada_runner="online", personal_runner=ON_THE_GATEWAY)
    await leave_on_ticket(setup, 0.10)
    nominal = await _stage_budget(setup)

    control = await _prepared(setup, max_turns=9, max_minutes=17)
    assert control.stage_input["budget"] == {"usd": pytest.approx(0.10), "max_turns": 9, "max_minutes": 17}

    await _reset(setup)
    await _scene_policy(setup, REQUIRED)
    run = await _prepared(setup, max_turns=9, max_minutes=17)
    budget = run.stage_input["budget"]
    assert budget == {"usd": nominal.usd, "max_turns": 9, "max_minutes": 17}, budget
    assert budget["usd"] > 0

    executor = _offered_on(setup)
    await _start(setup, run)
    [offer] = executor.offers.asked
    assert offer.max_minutes == budget["max_minutes"] == 17
    assert executor.specs[0].stage_input.budget.max_turns == 9


async def test_an_agent_whose_day_is_spent_still_runs_on_the_subscription(setup: Fixture) -> None:
    """The registry agent spent its daily budget on the gateway today. Its next gateway run is refused; a run
    on Ada's subscription spends none of that budget and starts (ADR 0241 §7: no USD cap of the agent's)."""
    await install_agent(setup)  # daily_usd: 5.0
    await _spend_as_agent(setup, 5.0, 0)
    await _scene(setup, ada_runner="online", personal_runner=ON_THE_GATEWAY)
    plan = agent_stage_plan(setup, agent="coordinateur")

    with pytest.raises(ApplicationError) as refused:
        await _prepare_with(plan)
    assert refused.value.type == "admission_refused" and "today" in str(refused.value), str(refused.value)

    await _scene_policy(setup, REQUIRED)
    prepared = await _prepare_with(plan)
    assert "refused" not in prepared, prepared
    run = await _run(str(prepared["run_id"]))
    assert (run.credential, run.agent_slug) == ("subscription", "coordinateur")
    assert await _key_rows(run.id) == []


async def _prepare_plain(setup: Fixture) -> dict[str, Any]:
    return await _prepare_with({**PLAN, "project_id": setup.project_id, "work_item_id": setup.work_item_id})


async def _prepare_with(plan: dict[str, Any]) -> dict[str, Any]:
    from tranibor_orchestrator.activities import stage

    return await stage.prepare_stage(plan)


async def _work_item(setup: Fixture) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        return item
