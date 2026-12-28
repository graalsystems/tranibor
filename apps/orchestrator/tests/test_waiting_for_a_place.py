# SPDX-License-Identifier: Apache-2.0
"""The workflows wait for a place under their organisation's limit, and go on (ADR 0379, S110-10).

The interpreter against the real activities and a real database; the trial and the eval matrix against stub
activities. Each history replays, and is archived in `tests/replay/histories`
(`TRANIBOR_RECORD_HISTORY=1` records it again).
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import time
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.worker import Replayer
from tranibor_testkit.interpreter import scripted, start, ticket, wait_state, wait_until

from .conftest import Fixture, recording_history, refine_result
from .kits.agent_places import Organisations, _ends, _item, _prepare, _run, limited_organisations
from .kits.stopped_run import stop_as_the_api_does
from .kits.waiting_runs import scheduled_on

pytestmark = pytest.mark.asyncio

PAST_THE_STAGE = ("awaiting_spec_approval", "awaiting_brief_approval")
HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"


async def _replays(history: Any, name: str) -> None:
    from tranibor_orchestrator.extension_parts import all_workflows

    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / f"{name}.json"
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


def _scheduled(history: Any) -> list[str]:
    return [
        event.activity_task_scheduled_event_attributes.activity_type.name
        for event in history.events
        if event.HasField("activity_task_scheduled_event_attributes")
    ]


@pytest.fixture
def organisations() -> Iterator[Organisations]:
    yield from limited_organisations()


@pytest.fixture
def asks_often(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_orchestrator.activities import agent_places

    monkeypatch.setattr(agent_places, "ASKS_AGAIN", timedelta(milliseconds=200))


async def _waiting_run(setup: Fixture) -> Any:
    """The work item's run once it waits for its place."""
    from sqlalchemy import select
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        async with session_scope(orgs="*") as session:
            query = select(Run).where(Run.work_item_id == setup.work_item_id, Run.place_asked_at.is_not(None))
            if (run := (await session.execute(query)).scalar_one_or_none()) is not None:
                return run
        await asyncio.sleep(0.05)
    raise AssertionError("no run waits for a place")


async def test_a_work_item_at_the_limit_waits_then_goes_on(
    setup: Fixture,
    organisations: Organisations,
    temporal_env: Any,
    worker_factory: Any,
    asks_often: None,
) -> None:
    """The run that came one too many: its work item is not marked dead, spends no attempt, and its stage runs
    once the agent at work has ended."""
    organisations.limits["northwind"] = 1
    working = (await _prepare(setup, await _item(setup, 2)))["run_id"]
    scripted(setup.adapters, refine_result())
    async with worker_factory():
        handle = await start(temporal_env, setup)
        waiting = await _waiting_run(setup)
        await asyncio.sleep(1.5)  # it asks several times
        assert (await ticket(setup)).failure is None, "the work item is not dead"
        run = await _run(waiting.id)
        assert run.status == "queued" and "1 of 1 agents at work" in run.queued_reason
        assert run.place_asked_at > waiting.place_asked_at, "it goes on asking"
        assert setup.adapters.executor.started == []
        assert (await handle.query("status"))["current_run"] == waiting.id

        await _ends(working)
        # The step after it: the specification's approval, or the brief's without the plugins' workflows.
        await wait_until(handle, "the stage ran", lambda s: s["state"] in PAST_THE_STAGE, timeout=60)
        assert [spec.run_id for spec in setup.adapters.executor.started] == [waiting.id]
        ran = await _run(waiting.id)
        assert ran.status == "succeeded" and ran.attempt == 1
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    asked = _scheduled(history)
    assert asked.count("prepare_stage") == 2, "prepared once there was a place"
    assert asked.count("ask_for_a_place") == 1, "however long it waited, one line of history"
    await _replays(history, "wi-waits-for-a-place-S110-10")


async def test_a_run_stopped_while_it_waits_goes_to_a_person(
    setup: Fixture,
    organisations: Organisations,
    temporal_env: Any,
    worker_factory: Any,
    asks_often: None,
) -> None:
    organisations.limits["northwind"] = 0
    async with worker_factory():
        handle = await start(temporal_env, setup)
        waiting = await _waiting_run(setup)
        await stop_as_the_api_does(waiting.id, "not today")
        await wait_state(handle, "needs_human", timeout=60)
        assert setup.adapters.executor.started == [], "it never started"
        assert (await _run(waiting.id)).status == "cancelled"
        assert (await ticket(setup)).failure is None
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()
    assert "start_run" not in _scheduled(history)
    await _replays(history, "wi-stopped-while-it-waits-for-a-place-S110-10")


def _stubs(asked: dict[str, list[Any]], waits: int, *, ended: bool = False) -> list[Any]:
    """The run's activities: the first `prepare_stage` says it waits, `ask_for_a_place` refuses `waits`
    times, then answers a place, or that the run ended."""

    def stub(name: str, answer: Any) -> Any:
        @activity.defn(name=name)
        async def run(received: dict[str, Any]) -> Any:
            asked.setdefault(name, []).append(received)
            return answer(received) if callable(answer) else answer

        return run

    def prepare(received: dict[str, Any]) -> dict[str, Any]:
        if len(asked["prepare_stage"]) == 1:
            return {"run_id": "r1", "waiting": "waiting for a place in its organisation (1 of 1)"}
        budget = {"usd": 0.3, "max_minutes": 10, "max_turns": 6}
        return {"run_id": "r1", "stage_input": {"run_id": "r1", "budget": budget}}

    def ask(received: dict[str, Any]) -> dict[str, Any]:
        if len(asked["ask_for_a_place"]) <= waits:
            raise ApplicationError(
                "no place", type="no_place_yet", next_retry_delay=timedelta(milliseconds=100)
            )
        return {"ended": True} if ended else {"place": True}

    return [
        stub("prepare_stage", prepare),
        stub("ask_for_a_place", ask),
        stub("start_run", {"run_id": "r1", "capabilities": [], "wait_queue": "executor-wait"}),
        stub("await_run", {"status": "finished", "result": {"status": "done", "summary": "sorted"}}),
        stub("collect_spend", {"cost_usd": 0.12}),
        stub("record_run_outcome", {"recorded": True}),
        stub("cancel_run", None),
        stub(
            "seed_eval_ticket",
            {"skipped": False, "reason": "", "plan": {"project_id": "p", "work_item_id": "w"}},
        ),
        stub("judge_eval_run", lambda p: {"fixture": p["fixture"], "ok": True, "skipped": False}),
        stub("summarize_eval_cell", lambda p: {"tools": p["tools"], "outcomes": p["outcomes"]}),
        stub("publish_matrix", {}),
    ]


TRIAL = {"project_id": "p", "work_item_id": "w", "spec": {"instructions": "Sort."}, "budget_usd": 0.3}
MATRIX = {"project_slug": "replay", "with_memory": [False], "fixtures": ["py-rounding-bug"], "live": True}


async def _play(env: Any, workflow: str, payload: dict[str, Any], activities: list[Any]) -> Any:
    from tranibor_orchestrator.extension_parts import all_workflows
    from tranibor_orchestrator.testing import workers_by_queue

    async with workers_by_queue(env.client, activities=activities, workflows=all_workflows()):
        handle = await env.client.start_workflow(
            workflow, payload, id=f"{workflow}-waits-for-a-place", task_queue="test"
        )
        return await handle.result(), await handle.fetch_history()


async def test_a_trial_waits_for_its_place(temporal_env: Any) -> None:
    asked: dict[str, list[Any]] = {}
    result, history = await _play(temporal_env, "AgentTrial", TRIAL, _stubs(asked, 3))
    assert result["status"] == "done" and result["budget_usd"] == 0.3
    assert asked["prepare_stage"][0] == asked["prepare_stage"][1], "the same run, the same attempt"
    assert len(asked["ask_for_a_place"]) == 4 and len(asked["start_run"]) == 1
    assert scheduled_on(history, "await_run") == ["executor-wait"], "apart from the starts (ADR 0371)"
    await _replays(history, "agent-trial-waits-for-a-place-S110-10")


async def test_a_trial_stopped_while_it_waits_is_not_started(temporal_env: Any) -> None:
    asked: dict[str, list[Any]] = {}
    result, _ = await _play(temporal_env, "AgentTrial", TRIAL, _stubs(asked, 1, ended=True))
    assert "start_run" not in asked and len(asked["await_run"]) == 1
    assert result["budget_usd"] == 0.3


async def test_an_eval_case_waits_for_its_place(temporal_env: Any) -> None:
    asked: dict[str, list[Any]] = {}
    result, history = await _play(temporal_env, "EvalMatrix", MATRIX, _stubs(asked, 2))
    assert [case["ok"] for case in result["results"][0]["outcomes"]] == [True]
    assert len(asked["start_run"]) == 1 and len(asked["ask_for_a_place"]) == 3
    assert scheduled_on(history, "await_run") == ["executor-wait"], "apart from the starts (ADR 0371)"
    await _replays(history, "evals-wait-for-a-place-S110-10")


async def test_a_matrix_cancelled_while_a_case_waits_closes_its_run(temporal_env: Any) -> None:
    from temporalio.client import WorkflowFailureError
    from tranibor_orchestrator.extension_parts import all_workflows
    from tranibor_orchestrator.testing import workers_by_queue

    asked: dict[str, list[Any]] = {}
    async with workers_by_queue(
        temporal_env.client, activities=_stubs(asked, 10_000), workflows=all_workflows()
    ):
        handle = await temporal_env.client.start_workflow(
            "EvalMatrix", MATRIX, id="matrix-cancelled-while-it-waits", task_queue="test"
        )
        while not asked.get("ask_for_a_place"):
            await asyncio.sleep(0.05)
        await handle.cancel()
        with pytest.raises(WorkflowFailureError):
            await handle.result()
    assert asked["cancel_run"] == [{"project_id": "p", "run_id": "r1"}]
