"""S89-19 (ADR 0264 §3, §7): a run on its work owner's subscription reserves nothing, mints no key, reads no
spend, and is booked apart.

A run S89-18 placed on `credential: subscription` is the vendor's own CLI on the person's own sign-in, at
their own runner. The platform pays nothing for it and measures none of it:

- `prepare_stage` reserves nothing (no `reserved:<run>` row) and asks no USD cap, the work item's, the
  project's day, the organisation's month or the agent's day: none bounds a run that spends no money of the
  organisation's. Its `budget.usd` stays the stage's nominal figure the contract requires (`usd > 0`), and
  nothing reserves or mints from it. The admission checks an extension declares see it as a subscription run
  (`RunRequest.credential`) with nothing to spend (`budget_usd` 0);
- `start_run` mints no gateway key: the executor that offers it to the runner gets none, and the run's row
  names none;
- `book_spend` reads no spend at a gateway and prices nothing: it books one ledger line of kind
  `subscription`, at 0, with the tokens its runner journaled (ADR 0304 §1; unmeasured when it journaled none),
  the provider and the model marked `(subscription)`. That line raises
  no budget alert and suspends no agent, however far past its monthly cap the agent's gateway runs left it
  (nor do the run's free tool calls: `apps/api/tests/test_subscription_tool_calls.py`);
- the interpreter leaves the result of a subscription run alone on a work item that earlier gateway runs left
  over its budget (behind the `subscription-outside-the-work-item-budget` marker), where a gateway run there
  goes to a person on budget;
- `max_turns` and `max_minutes` still bound it: the offer carries the minutes, the step the turns, and the
  orchestrator withdraws the offer of a run its minutes ran out on.

What a status ends, a cap does not: an agent suspended for its budget refuses its subscription runs too, until
a person lifts the suspension (ADR 0264 §7, the note of 2026-12-02).

Each test runs its gateway control: the same step placed on the platform does reserve, mint, read or get
refused, so a probe that saw nothing is a probe that looks."""

from __future__ import annotations

import base64
import json
import pathlib
from typing import Any

import pytest
from sqlalchemy import select
from temporalio.exceptions import ApplicationError
from tranibor_contracts import StageResult
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history, refine_result
from .kits.registry_agent import agent_stage_plan, install_agent
from .test_agent_monthly_cap import _spend_as_agent
from .test_budget_reservation import leave_on_ticket
from .test_budget_reservation_race import _org_month_cap, _project_day_cap
from .test_interpreter import _runs, _wait_until, start
from .test_placement import PLAN, REQUIRED, _prepared, _reset, _run, _scene, _scene_policy, _start

ROOT = pathlib.Path(__file__).resolve().parents[3]
HISTORIES = ROOT / "tests" / "replay" / "histories"
#: The control: the same step, on the platform, on the organisation's gateway.
ON_THE_GATEWAY = {"placement": "never", "credential": ["gateway"]}
#: The marker, by its id: a patch id is never renamed, and a history holds it by this name.
MARKER = "subscription-outside-the-work-item-budget"
#: What the earlier gateway runs left on the work item: two cents past its budget.
OVERSPENT = -0.02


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


def _answered_on_the_runner(setup: Fixture, result: StageResult) -> Any:
    """The outpost executor as the project's, where Ada's runner claims each offer at once and its run ends
    with `result`, as her runner would post it."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.fakes.outpost_runs import FakeRunOffers

    class Answering(OutpostRunExecutor):
        def __init__(self) -> None:
            super().__init__(FakeRunOffers())

        async def start(self, spec: Any) -> Any:
            ref = await super().start(spec)
            self.offers.claim(spec.run_id)
            self.offers.end(spec.run_id, 0)
            return ref

        async def fetch_result(self, _ref: Any) -> StageResult:
            return result

    executor = Answering()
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


def _a_fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """The day and the month every USD cap reads, fixed at the test's start: a test that crosses midnight
    UTC (or a month's end) reads the same period before and after."""
    from tranibor_api.services import budgets

    day, month = budgets.start_of_day(), budgets.start_of_month()
    monkeypatch.setattr(budgets, "start_of_day", lambda: day)
    monkeypatch.setattr(budgets, "start_of_month", lambda: month)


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


async def _update_run(run_id: str, **fields: Any) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        for name, value in fields.items():
            setattr(run, name, value)


async def _reserved_before_the_deploy(setup: Fixture, run_id: str, usd: float) -> None:
    """The `reserved:<run>` row `prepare_stage` wrote for a subscription run before S89-19 was deployed: its
    reuse path keeps it, and nothing but the run's end closes it."""
    from datetime import timedelta

    from tranibor_api.db.models import GatewayKeyRow
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow
    from tranibor_orchestrator.activities.run_key import reservation_id

    async with session_scope() as session:
        session.add(
            GatewayKeyRow(
                key_id=reservation_id(run_id),
                run_id=run_id,
                project_id=setup.project_id,
                budget_usd=usd,
                expires_at=utcnow() + timedelta(hours=1),
            )
        )


async def _collect(setup: Fixture, run_id: str) -> dict[str, Any]:
    from tranibor_orchestrator.activities.stage import collect_spend

    return await collect_spend({"project_id": setup.project_id, "run_id": run_id})


# ───────────────────────── nothing reserved, nothing minted ─────────────────────────


async def test_no_key_is_minted_and_no_reservation_made(setup: Fixture) -> None:
    """Ada's run on her runner, on her subscription: `prepare_stage` writes no reservation, and `start_run`
    hands the outpost executor no key, mints none at the gateway and names none on the run (ADR 0264 §3)."""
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


async def test_the_admission_checks_see_a_subscription_run(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An extension's admission check (`tranibor_core.admission`) tells a subscription run from a free one: it
    sees `credential: subscription` and nothing to spend, where the gateway control shows `gateway` and the
    money reserved for it (ADR 0264 §3, the note of 2026-12-02)."""
    from tranibor_core import admission

    seen: list[admission.RunRequest] = []
    monkeypatch.setattr(admission, "_CHECKS", {})
    admission.declare_admission("recorder", seen.append)
    nominal = await _stage_budget(setup)

    await _scene(setup, ada_runner="online", personal_runner=ON_THE_GATEWAY)
    control = await _prepared(setup)
    await _reset(setup)
    await _scene_policy(setup, REQUIRED)
    run = await _prepared(setup)

    on_the_gateway, on_the_subscription = seen
    assert (on_the_gateway.credential, on_the_gateway.budget_usd) == ("gateway", nominal.usd)
    assert control.stage_input["budget"]["usd"] == nominal.usd
    assert (on_the_subscription.credential, on_the_subscription.budget_usd) == ("subscription", 0.0)
    assert on_the_subscription.run_id == run.id


# ───────────────────────── booked apart, outside every USD cap ─────────────────────────


async def test_a_subscription_line_spares_the_project_day(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The work item's budget, the project's day and the organisation's month are spent. On the gateway the
    step is refused on budget; on Ada's subscription it is prepared, started, and booked as one line of kind
    `subscription` at 0, unmeasured, which none of those caps counts. No spend is read at the gateway, even
    for a run that a start before S89-19 gave a key, and nothing is priced (ADR 0264 §7)."""
    _a_fixed_clock(monkeypatch)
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

    from tranibor_orchestrator.activities import outcome

    monkeypatch.setattr(setup.adapters.gateway, "spend", no_spend_read)
    monkeypatch.setattr(outcome, "priced_spend", nothing_priced)
    await _scene_policy(setup, REQUIRED)
    before = await _spent(setup)

    run = await _prepared(setup)
    _offered_on(setup)
    await _start(setup, run)
    # A run started before S89-19 had a key: its spend is still read at no gateway, and the key is revoked.
    await _update_run(run.id, gateway_key_id="sk-before-the-deploy")
    # What the work item's earlier runs counted: seven model calls, one run, five seconds.
    await _work_item_totals(setup, {"requests": 7, "runs": 1, "duration_s": 5.0})
    booked = await _collect(setup, run.id)
    await _collect(setup, run.id)  # counted once

    [line] = await _ledger(run.id)
    assert line.kind == "subscription"
    assert (line.cost_usd, line.cost_eur) == (0, 0)
    assert line.model == "claude-sonnet-5-5 (subscription)"
    assert line.provider == "anthropic"
    assert (line.tokens_in, line.tokens_out, line.tokens_cached, line.tokens_cache_write) == (0, 0, 0, 0)
    assert await _spent(setup) == before, "no USD cap counts the line"
    assert "sk-before-the-deploy" in setup.adapters.gateway.revoked

    spent = await _run(run.id)
    assert spent.spend_collected and spent.cost_usd == 0
    assert spent.tokens["priced_by"] == "none" and spent.tokens["unmeasured"] is True, spent.tokens
    assert "requests" not in spent.tokens, "a subscription run's model calls are not counted: unknown"
    assert spent.tokens["runs"] == 1
    assert booked["cost_usd"] == 0 and booked["ticket_cost_usd"] == before["ticket"]
    assert booked["credential"] == "subscription", "what the interpreter reads to leave its result alone"
    item = await _work_item(setup)
    assert "requests" not in item.totals, "the work item's model calls are unknown from now on"
    assert item.totals["runs"] == 2 and item.totals["duration_s"] > 5.0, item.totals


async def _journaled(run_id: str, *payloads: dict[str, Any]) -> None:
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        for seq, payload in enumerate(payloads, start=900):
            session.add(RunEvent(run_id=run_id, seq=seq, type="model.usage", payload=payload, ts=utcnow()))


async def test_the_tokens_the_vendor_s_cli_counted_are_booked_and_cost_nothing(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runner journaled two turns: the ledger line, the run and the work item hold their sum, once, and
    still no money. The run is measured; its model calls stay unknown (ADR 0304 §1-§2)."""
    _a_fixed_clock(monkeypatch)
    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    run = await _prepared(setup)
    _offered_on(setup)
    await _start(setup, run)
    await _work_item_totals(setup, {"requests": 7, "runs": 1, "tokens_in": 10, "tokens_out": 1})
    before = await _spent(setup)
    sonnet = {"tokens_in": 1500, "tokens_out": 90, "tokens_cached": 1200, "tokens_cache_write": 250}
    await _journaled(
        run.id,
        {"models": {"claude-sonnet-5-5": sonnet, "claude-haiku-5-5": {"tokens_in": 40, "tokens_out": 3}}},
        {"models": {"claude-sonnet-5-5": {"tokens_in": 60, "tokens_out": 7, "tokens_cached": 50}}},
    )

    booked = await _collect(setup, run.id)
    await _collect(setup, run.id)  # counted once

    counted = (1600, 100, 1250, 250)
    [line] = await _ledger(run.id)
    assert (line.tokens_in, line.tokens_out, line.tokens_cached, line.tokens_cache_write) == counted
    assert (line.kind, line.cost_usd, line.cost_eur) == ("subscription", 0, 0)
    assert await _spent(setup) == before, "no USD cap counts it"
    spent = await _run(run.id)
    names = ("tokens_in", "tokens_out", "tokens_cached", "tokens_cache_write")
    assert tuple(spent.tokens[name] for name in names) == counted
    assert spent.tokens["unmeasured"] is False and spent.tokens["priced_by"] == "none"
    assert "requests" not in spent.tokens
    assert tuple(booked[name] for name in names) == counted and booked["cost_usd"] == 0
    item = await _work_item(setup)
    assert (item.totals["tokens_in"], item.totals["tokens_out"]) == (1610, 101), "added, once"


async def test_the_round_trips_the_vendor_s_cli_counted_are_the_run_s_requests(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0326: runs on a lent subscription recorded `requests: 0` and no tokens on 2026-12-17. The runner
    now journals each turn's round trips (`num_turns`): the run says them, and the work item keeps counting
    its own."""
    _a_fixed_clock(monkeypatch)
    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    run = await _prepared(setup)
    _offered_on(setup)
    await _start(setup, run)
    await _work_item_totals(setup, {"requests": 7, "runs": 1, "tokens_in": 10, "tokens_out": 1})
    sonnet = {"tokens_in": 1500, "tokens_out": 90}
    await _journaled(
        run.id, {"models": {"claude-sonnet-5-5": sonnet}, "requests": 30}, {"models": {}, "requests": 7}
    )

    booked = await _collect(setup, run.id)

    spent = await _run(run.id)
    assert spent.tokens["requests"] == 37 and booked["requests"] == 37
    assert spent.tokens["tokens_in"] == 1500 and spent.cost_usd == 0, "counted, and still no money"
    item = await _work_item(setup)
    assert item.totals["requests"] == 44, "every run of the work item told its calls"


async def test_a_subscription_line_suspends_no_agent(setup: Fixture) -> None:
    """The registry agent's gateway runs spent 5 USD this month, and its monthly cap was lowered to 4 (or a
    person resumed it after its 100 % stop). Its run on Ada's subscription is prepared, started and booked:
    the 0 line raises no alert and suspends nothing (ADR 0264 §7: no USD cap of the agent's counts it).

    The control: a gateway run's line, however small, suspends it. Suspended, it refuses its subscription runs
    too: a status, which a person lifts, ends every run, where a cap counts only what the gateway spent (the
    note of 2026-12-02 under ADR 0264 §7)."""
    from tranibor_api.db.models import Agent, AuditLog, BudgetAlert
    from tranibor_api.db.session import session_scope

    await install_agent(setup)
    await _spend_as_agent(setup, 5.0, 0)
    await _agent_budget(setup, {"monthly_usd": 4.0})
    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    plan = agent_stage_plan(setup, agent="coordinateur")
    async with session_scope() as session:
        alerts_before = len((await session.execute(select(BudgetAlert))).scalars().all())

    prepared = await _prepare_with(plan)
    assert "refused" not in prepared, prepared
    run = await _run(str(prepared["run_id"]))
    assert (run.credential, run.agent_slug) == ("subscription", "coordinateur")
    _offered_on(setup)
    await _start(setup, run)
    await _collect(setup, run.id)

    async with session_scope() as session:
        agent = (await session.execute(select(Agent).where(Agent.slug == "coordinateur"))).scalar_one()
        suspensions = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "agent.budget_suspend")))
            .scalars()
            .all()
        )
        alerts = (await session.execute(select(BudgetAlert))).scalars().all()
    assert agent.status == "active", "a subscription line suspends no agent"
    assert suspensions == []
    assert len(alerts) == alerts_before, "a subscription line raises no budget alert"

    # The control: a gateway run's line of one cent, booked the same way, suspends it.
    await _spend_as_agent(setup, 0.01, 1)
    async with session_scope() as session:
        agent = (await session.execute(select(Agent).where(Agent.slug == "coordinateur"))).scalar_one()
        suspensions = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "agent.budget_suspend")))
            .scalars()
            .all()
        )
    assert agent.status == "suspended" and len(suspensions) == 1, "a gateway line past the cap suspends it"

    with pytest.raises(ApplicationError) as suspended:
        await _prepare_with({**plan, "attempt": 2})
    assert suspended.value.type == "AgentUnavailable" and "suspended" in str(suspended.value), str(
        suspended.value
    )


async def test_a_reservation_from_before_the_deploy_is_closed_at_the_end(setup: Fixture) -> None:
    """A subscription run `prepare_stage` reserved for before S89-19 was deployed keeps that `reserved:<run>`
    row (its reuse path): booking the run closes it, so it holds the work item's and the day's money no
    longer."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.budgets import open_reservations

    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    run = await _prepared(setup)
    await _reserved_before_the_deploy(setup, run.id, 2.5)
    _offered_on(setup)
    await _start(setup, run)
    async with session_scope() as session:
        assert await open_reservations(session, work_item_id=setup.work_item_id) == 2.5

    await _collect(setup, run.id)

    [row] = await _key_rows(run.id)
    assert row.revoked, "the reservation is closed"
    async with session_scope() as session:
        assert await open_reservations(session, work_item_id=setup.work_item_id) == 0


# ───────────────────────── the work item's budget, at the interpreter ─────────────────────────


async def _over_budget(setup: Fixture, personal_runner: dict[str, Any]) -> None:
    """Ada's space, her runner online, `core-simple` pinned, and the work item two cents past its budget,
    spent by earlier gateway runs."""
    await _scene(setup, ada_runner="online", personal_runner=personal_runner)
    await use_workflow(setup)
    await leave_on_ticket(setup, OVERSPENT)


async def _state_reasons(setup: Fixture) -> list[str]:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import EventType

    async with session_scope() as session:
        rows = (
            await session.execute(
                select(Event).where(
                    Event.work_item_id == setup.work_item_id,
                    Event.type == str(EventType.WORKITEM_STATE_CHANGED),
                )
            )
        ).scalars()
        return [str((row.payload or {}).get("reason", "")) for row in rows]


async def _decided(temporal_env: Any, worker_factory: Any, setup: Fixture) -> tuple[dict[str, Any], Any]:
    """Run the work item until `t-refine` is decided; its status then, and its history once stopped."""
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_until(
            handle,
            "t-refine is decided",
            lambda s: s["state"] in {"awaiting_spec_approval", "needs_human"},
        )
        status = await handle.query("status")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        return status, await handle.fetch_history()


def _record(name: str, history: Any) -> None:
    if recording_history():
        target = HISTORIES / name
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


@pytest.mark.parametrize("credential", ["subscription", "gateway"])
async def test_an_overspent_work_item_keeps_its_subscription_run_s_result(
    setup: Fixture, temporal_env: Any, worker_factory: Any, credential: str
) -> None:
    """Earlier gateway runs left the work item two cents past its budget. On the gateway, `t-refine` does not
    start and the work item goes to a person on budget. On Ada's subscription it runs, ends `done`, and the
    interpreter leaves that result alone: the work item's USD cap does not count a run that spent none of the
    organisation's money (ADR 0264 §7), so it moves on to the spec's approval."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    await _over_budget(setup, REQUIRED if credential == "subscription" else ON_THE_GATEWAY)
    executor = _answered_on_the_runner(setup, refine_result())

    status, history = await _decided(temporal_env, worker_factory, setup)

    reasons = await _state_reasons(setup)
    over = await _spent(setup)
    if credential == "gateway":
        assert status["state"] == "needs_human", (status, reasons)
        assert any(reason.startswith("budget") for reason in reasons), reasons
        assert executor.offers.asked == [] and await _runs(setup) == 0
        return
    assert status["state"] == "awaiting_spec_approval", (status, reasons)
    assert not any(reason.startswith("budget") for reason in reasons), reasons
    [offer] = executor.offers.asked
    run = await _run(offer.run_id)
    assert (run.credential, run.result["status"]) == ("subscription", "done"), run.status
    assert status["cost_usd"] == pytest.approx(over["ticket"]), "the work item is still past its budget"
    assert over["ticket"] > (await _stage_ticket_budget(setup))

    await Replayer(workflows=all_workflows()).replay_workflow(history)
    _record("wi-subscription-over-budget-S89-19.json", history)


async def test_a_history_from_before_the_marker_replays_unchanged(
    setup: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Played as the code before the marker played it, the subscription run's `done` became a person's
    decision on budget. Replayed against the code of today, that history takes the same decision: the marker
    is not in it, so the old path is played again. `tests/replay/test_replay.py` replays the archived one."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows
    from tranibor_orchestrator.workflows import interpreter

    real = interpreter.workflow.patched
    monkeypatch.setattr(
        interpreter.workflow, "patched", lambda marker: False if marker == MARKER else real(marker)
    )
    await _over_budget(setup, REQUIRED)
    _answered_on_the_runner(setup, refine_result())

    status, history = await _decided(temporal_env, worker_factory, setup)

    assert status["state"] == "needs_human", status
    assert any(reason.startswith("budget") for reason in await _state_reasons(setup))
    monkeypatch.undo()
    assert interpreter.workflow.patched is real
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    _record("wi-subscription-over-budget-before-the-marker-S89-19.json", history)
    assert interpreter.SUBSCRIPTION_OUTSIDE_THE_WORK_ITEM_BUDGET == MARKER


@pytest.mark.parametrize(
    ("name", "markers", "state"),
    [
        ("wi-subscription-over-budget-S89-19.json", {MARKER}, "awaiting_spec_approval"),
        ("wi-subscription-over-budget-before-the-marker-S89-19.json", set(), "needs_human"),
    ],
)
async def test_the_archived_histories_are_what_they_say(name: str, markers: set[str], state: str) -> None:
    """`tests/replay/test_replay.py` replays both archived histories against the code of today. Each is what
    its name says: the one recorded with the marker asked it and moved on to the approval; the one recorded
    before it never asked it and went to a person. Each ran `t-refine` once, on the subscription."""
    events = json.loads((HISTORIES / name).read_text(encoding="utf-8"))["events"]
    asked = {
        json.loads(base64.b64decode(payload["data"]))["id"]
        for event in events
        if event["eventType"] == "EVENT_TYPE_MARKER_RECORDED"
        for payload in event["markerRecordedEventAttributes"]["details"]
        .get("patch-data", {})
        .get("payloads", [])
    }
    started = [
        event
        for event in events
        if event["eventType"] == "EVENT_TYPE_ACTIVITY_TASK_SCHEDULED"
        and event["activityTaskScheduledEventAttributes"]["activityType"]["name"] == "start_run"
    ]
    spends = [
        json.loads(base64.b64decode(payload["data"]))
        for event in events
        if event["eventType"] == "EVENT_TYPE_ACTIVITY_TASK_COMPLETED"
        for payload in event["activityTaskCompletedEventAttributes"].get("result", {}).get("payloads", [])
        if '"credential"' in base64.b64decode(payload["data"]).decode("utf-8")
    ]
    assert asked & {MARKER} == markers and len(started) == 1, (name, sorted(asked), len(started))
    [spend] = spends
    assert spend["credential"] == "subscription" and spend["ticket_cost_usd"] > spend["ticket_budget_usd"]
    [ended] = [
        json.loads(base64.b64decode(payload["data"]))
        for event in events
        if event["eventType"] == "EVENT_TYPE_WORKFLOW_EXECUTION_COMPLETED"
        for payload in event["workflowExecutionCompletedEventAttributes"]["result"]["payloads"]
    ]
    assert ended["state"] == state, ended


# ───────────────────────── what still bounds it ─────────────────────────


async def test_the_nominal_budget_and_limits_are_kept(setup: Fixture) -> None:
    """Ten cents are left on the work item. On the gateway the run's budget is those ten cents; on Ada's
    subscription it keeps the stage's nominal figure, which bounds nothing. Its turns and minutes are the
    step's, as the gateway run's are, and the offer carries the minutes to the runner (ADR 0264 §7)."""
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


async def test_the_minutes_end_a_subscription_run(setup: Fixture) -> None:
    """Ada's runner claimed the run and never ends it. Once the wait the interpreter gives it (its
    `max_minutes` plus ten, here a few milliseconds) runs out, the run is closed `timeout` and its offer is
    withdrawn, so her runner is told to stop: no USD cap ends a subscription run, its minutes do."""
    from tranibor_orchestrator.activities.stage import await_run

    await _scene(setup, ada_runner="online", personal_runner=REQUIRED)
    run = await _prepared(setup)
    executor = _offered_on(setup)
    await _start(setup, run)
    executor.offers.claim(run.id)

    awaited = await await_run(
        {"project_id": setup.project_id, "run_id": run.id, "timeout_minutes": 0.0005, "poll_seconds": 0.01}
    )

    assert awaited["status"] == "timed_out" and awaited["result"]["reason"] == "timeout", awaited
    assert executor.offers.withdrawn == [run.id]
    assert executor.offers.offers[run.id].state == "cancelled", "withdrawn: her runner is told to stop"
    closed = await _run(run.id)
    assert closed.status == "failed" and closed.result["reason"] == "timeout"


async def test_an_agent_whose_day_is_spent_still_runs_on_the_subscription(setup: Fixture) -> None:
    """The registry agent spent its daily budget on the gateway today. Its next gateway run is refused; a run
    on Ada's subscription spends none of that budget and starts (ADR 0264 §7: no USD cap of the agent's)."""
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


async def _agent_budget(setup: Fixture, budget: dict[str, Any]) -> None:
    """The registry agent's version, with `budget` as its budget."""
    from tranibor_api.db.models import AgentVersion
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        version = (await session.execute(select(AgentVersion))).scalars().one()
        version.spec = {**dict(version.spec), "budget": budget}


async def _work_item(setup: Fixture) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        return item


async def _work_item_totals(setup: Fixture, totals: dict[str, Any]) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.totals = totals


async def _stage_ticket_budget(setup: Fixture) -> float:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.budgets import ticket_budget
    from tranibor_orchestrator.activities.base import project_bundle

    async with session_scope() as session:
        bundle = await project_bundle(session, setup.project_id)
        return float(ticket_budget(bundle.engine, await session.get(WorkItem, setup.work_item_id)))
