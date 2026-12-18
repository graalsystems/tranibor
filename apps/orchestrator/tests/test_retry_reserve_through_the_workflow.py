"""A guard stop on green evidence is retried on a reserve, through the real workflow (#1922, ADR 0287).

`test_retry_reserve_after_guard_stop.py` proves the decision in `prepare_stage`. These run the actual
workflow of a work item on the time-skipping Temporal server and the fakes: a scripted runner whose attempts
end `loop` with measured green evidence, then what the second attempt is given, the journal, and where the
item ends up.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_contracts import StageInput, StageResult
from tranibor_testkit.interpreter import query_status, start
from tranibor_testkit.workflows import CORE_SIMPLE, use_workflow

from .conftest import Fixture, refine_result
from .test_budget_reservation import _engine, leave_on_ticket
from .test_interpreter import _runs, _ticket, _wait_state, _wait_until
from .test_retry_reserve_after_guard_stop import GREEN, _stage_usd

pytestmark = pytest.mark.asyncio

#: `t-refine` allows 2 attempts in the core's workflow; three make room for a retry of the retry.
THREE_ATTEMPTS = CORE_SIMPLE.replace(
    "on_fail: { to: inbox, max_attempts: 2, escalate_to: needs_human }",
    "on_fail: { to: inbox, max_attempts: 3, escalate_to: needs_human }",
)


def _stopped(summary: str = "stopped by the runner: loop") -> StageResult:
    return StageResult.model_validate(
        {"status": "failed", "reason": "loop", "summary": summary, "evidence": GREEN}
    )


class Runner:
    """The scripted runner: one result per attempt, its budget noted and a cost left in the ledger."""

    def __init__(self, setup: Fixture, results: list[StageResult], spends: list[float]) -> None:
        self.setup = setup
        self.results = results
        self.spends = spends
        self.budgets: list[float] = []

    async def __call__(self, stage_input: StageInput) -> StageResult:
        n = len(self.budgets)
        self.budgets.append(stage_input.budget.usd)
        if self.spends[n]:
            from tranibor_api.db.models import CostLedger
            from tranibor_api.db.session import session_scope
            from tranibor_core import utcnow

            async with session_scope() as session:
                session.add(
                    CostLedger(
                        project_id=self.setup.project_id,
                        work_item_id=self.setup.work_item_id,
                        run_id=stage_input.run_id,
                        kind="model",
                        cost_usd=self.spends[n],
                        ts=utcnow(),
                    )
                )
        return self.results[n]


async def _journal(setup: Fixture) -> list[dict[str, Any]]:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (
            await session.execute(
                select(Event).where(Event.work_item_id == setup.work_item_id).order_by(Event.id)
            )
        ).scalars()
        return [dict(row.payload) for row in rows if row.payload.get("reason") == "retry_reserve"]


async def _requests(setup: Fixture) -> list[dict[str, Any]]:
    """What a person was asked: the payloads of the work item's human requests."""
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (
            await session.execute(select(HumanRequest).where(HumanRequest.work_item_id == setup.work_item_id))
        ).scalars()
        return [dict(row.payload) for row in rows]


async def _run_workflow(
    setup: Fixture,
    temporal_env: Any,
    worker_factory: Callable[[], Any],
    runner: Runner,
    settle: Callable[[Any], Awaitable[None]],
    *,
    source: str = CORE_SIMPLE,
) -> str:
    """Runs the work item until `settle` returns, then stops it; returns the state it was in before the stop,
    since a stop now moves it to its workflow's abandon state (ADR 0308 §6)."""
    await use_workflow(setup, source)
    setup.adapters.executor.handler = runner
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await settle(handle)
        # The workflow's own state, as `_wait_state` read it: the work item's row follows it a moment later.
        status = await query_status(handle)
        assert status is not None, "the workflow answers its status query"
        reached = str(status["state"])
        await handle.signal("control", {"action": "stop"})
        await handle.result()
    return reached


async def test_the_second_attempt_gets_the_reserve_and_the_item_goes_on(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    stage = min(await _stage_usd(setup), 5.0)
    await leave_on_ticket(setup, 0.69)  # FON-319: the stopped attempt spends 0.30 of it, 0.39 would remain
    runner = Runner(setup, [_stopped(), refine_result("spec after the reserve")], [0.3, 0.0])

    async def settle(handle: Any) -> None:
        await _wait_state(handle, "awaiting_spec_approval")

    reached = await _run_workflow(setup, temporal_env, worker_factory, runner, settle)

    assert runner.budgets[0] == pytest.approx(0.69)
    assert runner.budgets[1] == pytest.approx(stage), "the reserve, not the 0.39 $ remainder"
    assert runner.budgets[1] > 0.39
    assert await _runs(setup) == 2
    [event] = await _journal(setup)
    assert event["granted"] is True and event["stopped_by"] == "loop"
    assert event["spent_usd"] == pytest.approx(0.3)
    assert event["left_usd"] == pytest.approx(0.39)
    assert event["reserved_usd"] == pytest.approx(stage)
    assert event["previous_run"].endswith("-t-refine-1") and event["run_id"].endswith("-t-refine-2")
    item = await _ticket(setup)
    assert reached == "awaiting_spec_approval"
    assert item.budget_top_up_usd == pytest.approx(stage - 0.39), "the budget lacked this much"
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        first = await session.get(Run, event["previous_run"])
        assert first is not None and first.result is not None
        assert "reserved for the retry" in first.result["summary"]


async def test_a_second_stop_goes_to_a_person_without_a_second_reserve(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    stage = min(await _stage_usd(setup), 5.0)
    await leave_on_ticket(setup, 0.69)
    # The workflow would allow a third attempt: only the once-per-stage rule and the money stop it.
    runner = Runner(
        setup, [_stopped(), _stopped("again"), refine_result("never")], [0.3, stage - 0.005, 0.0]
    )  # the retry spends all but 0.005 $ of its reserve

    async def settle(handle: Any) -> None:
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "a person is asked", lambda s: s["pending_request"])

    reached = await _run_workflow(setup, temporal_env, worker_factory, runner, settle, source=THREE_ATTEMPTS)

    assert len(runner.budgets) == 2, "the third attempt never started"
    assert runner.budgets[1] == pytest.approx(stage)
    assert await _runs(setup) == 2
    events = await _journal(setup)
    assert [e["granted"] for e in events] == [True], "one reserve, none for the retry of the retry"
    item = await _ticket(setup)
    assert reached == "needs_human"
    assert item.budget_top_up_usd == pytest.approx(stage - 0.39), "no second top-up"
    [asked] = [r for r in await _requests(setup) if r.get("reason") == "budget"]
    assert "bound by ticket" in asked["summary"], "a person decides, on the ticket's budget"


async def test_a_project_cap_that_refuses_the_reserve_stops_the_retry_and_says_why(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope

    await leave_on_ticket(setup, 0.69)
    spent = float((await _engine(setup)).budget_ticket("M")) - 0.69
    async with session_scope() as session:
        row = (
            await session.execute(
                select(PolicyDef).where(PolicyDef.project_id == setup.project_id, PolicyDef.is_active)
            )
        ).scalar_one()
        doc = json.loads(json.dumps(row.json_doc))
        # The project's day holds what the ticket spent and 0.70 $ more: the first attempt gets its 0.69 $,
        # and 0.40 $ are left once it has spent 0.30 $, less than the reserve.
        doc.setdefault("budgets", {})["daily_project_usd"] = spent + 0.70
        row.json_doc = doc
    runner = Runner(setup, [_stopped(), refine_result("never")], [0.3, 0.0])

    async def settle(handle: Any) -> None:
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "a person is asked", lambda s: s["pending_request"])

    reached = await _run_workflow(setup, temporal_env, worker_factory, runner, settle)

    assert len(runner.budgets) == 1, "the retry did not start"
    assert await _runs(setup) == 1, "no run was created for the refused retry"
    [event] = await _journal(setup)
    assert event["granted"] is False and event["top_up_usd"] == 0
    item = await _ticket(setup)
    assert reached == "needs_human"
    assert not item.budget_top_up_usd, "no money granted for a run that did not start"
    from tranibor_api.db.models import Run

    async with session_scope() as session:
        assert await session.get(Run, event["run_id"]) is None
    [summary] = [r["summary"] for r in await _requests(setup) if r.get("reason") == "budget"]
    assert "stopped by the runner (loop)" in summary
    assert "cannot be given it" in summary and "project_day" in summary
    assert "Max budget" not in summary


async def test_the_reserve_is_bounded_by_its_cap(
    setup: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_orchestrator.config import get_settings

    monkeypatch.setattr(get_settings(), "guard_retry_reserve_max_usd", 0.45)
    await leave_on_ticket(setup, 0.40)
    runner = Runner(setup, [_stopped(), refine_result("spec")], [0.3, 0.0])

    async def settle(handle: Any) -> None:
        await _wait_state(handle, "awaiting_spec_approval")

    await _run_workflow(setup, temporal_env, worker_factory, runner, settle)
    assert runner.budgets[1] == pytest.approx(0.45), "the cap, not the stage's allotment"


@pytest.mark.parametrize(
    "stopped",
    [
        StageResult.model_validate(
            {"status": "failed", "reason": "tests_failed", "summary": "red", "evidence": GREEN}
        ),
        StageResult.model_validate(
            {
                "status": "failed",
                "reason": "loop",
                "summary": "loop, tests red",
                "evidence": {**GREEN, "facts": {**GREEN["facts"], "tests_failed": 2}},
            }
        ),
        StageResult.model_validate(
            {
                "status": "failed",
                "reason": "loop",
                "summary": "loop, evidence told by the agent",
                "evidence": {"facts": GREEN["facts"], "measured": []},
            }
        ),
    ],
    ids=["not a guard stop", "evidence red", "evidence not measured"],
)
async def test_without_a_guard_stop_on_measured_green_evidence_the_retry_keeps_the_remainder(
    setup: Fixture, temporal_env: Any, worker_factory: Any, stopped: StageResult
) -> None:
    await leave_on_ticket(setup, 0.69)
    runner = Runner(setup, [stopped, refine_result("spec")], [0.3, 0.0])

    async def settle(handle: Any) -> None:
        await _wait_state(handle, "awaiting_spec_approval")

    await _run_workflow(setup, temporal_env, worker_factory, runner, settle)
    assert runner.budgets[1] == pytest.approx(0.39), "the remainder, as before"
    assert not await _journal(setup)
    assert not (await _ticket(setup)).budget_top_up_usd
