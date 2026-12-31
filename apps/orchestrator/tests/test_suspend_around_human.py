"""S35-03 — an answered question costs ONE run with an executor that can suspend (ADR 0016).

Without `suspend`/`resume`, the answer replays the stage: a second run, from scratch
(`test_reprise_apres_escalade.test_une_reponse_reprend_l_etape_qui_a_pose_la_question`, two
runs). With them, the run's sandbox is suspended while the person answers, and THAT run goes on
with the answer. Past `sandbox.suspend_max_hours`, the sandbox is destroyed and the answer
replays the stage as before. Played on the fakes, in skipped time; the history of the first
scenario is archived for `tests/replay`.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from datetime import timedelta
from typing import Any

import pytest
from tranibor_contracts import StageResult, StageStatus
from tranibor_testkit.interpreter import idle_on_a_timer_after
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history, refine_result
from .kits.catalogue import MODEL, catalogue_model, data_policy
from .kits.escalation import requests_of
from .kits.waiting_runs import scheduled_on
from .test_interpreter import _runs, _wait_state, _wait_until, scripted, start

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"

QUESTION = StageResult(
    status=StageStatus.NEEDS_HUMAN,
    summary="which currency?",
    reason="question",
    questions=[{"text": "Which currency for credit notes?", "options": ["EUR", "order currency"]}],
)


def _can_suspend(setup: Fixture) -> Any:
    executor = setup.adapters.executor
    executor.capabilities = frozenset({"suspend", "resume"})
    return executor


async def _answer(handle: Any, setup: Fixture) -> None:
    asked = next(d for d in await requests_of(setup) if d.kind == "question")
    await handle.signal(
        "human_decision",
        {
            "request_id": asked.id,
            "kind": "question",
            "approved": False,
            "answer": "the order currency",
            "decided_by": "vincent",
        },
    )


async def _run_row(setup: Fixture) -> Any:
    from sqlalchemy import select
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        (run,) = (await session.execute(select(Run).where(Run.work_item_id == setup.work_item_id))).scalars()
        session.expunge(run)
        return run


async def test_an_answered_question_costs_one_run_not_two(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    await use_workflow(setup)
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    executor = _can_suspend(setup)
    scripted(setup.adapters, QUESTION, refine_result("spec"))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "the question is asked", lambda s: s["pending_request"])
        (first,) = [spec.run_id for spec in executor.started]
        assert [run for run, _ in executor.suspended] == [first], "the sandbox waits, suspended"

        await _answer(handle, setup)
        await _wait_state(handle, "awaiting_spec_approval")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    assert scheduled_on(history, "await_run") == ["executor-wait"] * 2, "resumed, it is followed there too"
    assert await _runs(setup) == 1, "the answer resumed the run instead of starting a second one"
    assert executor.resumed == [first]
    assert len(executor.started) == 1, "no second start, no second sandbox"
    run = await _run_row(setup)
    prompt = run.stage_input["playbook"]["prompt"]
    assert "Which currency for credit notes?" in prompt and "the order currency" in prompt
    assert run.tokens["runs"] == 1 and run.tokens["resumed"] == 1
    item_runs = (await _work_item_totals(setup)).get("runs")
    assert item_runs == 1, "the work item counts one run"
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / "wi-suspend-around-human-S35-03.json"
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_past_the_bound_the_sandbox_is_gone_and_the_stage_replays(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    await use_workflow(setup)
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    executor = _can_suspend(setup)
    scripted(setup.adapters, QUESTION, refine_result("spec"))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "the question is asked", lambda s: s["pending_request"])
        (first,) = [spec.run_id for spec in executor.started]
        await idle_on_a_timer_after(handle, "suspend_run")
        # The default policy bound is 24 hours, counted from `suspend_run`: a jump of 24 hours
        # taken after it ends just past the bound. Not 25: the bound's timer would fire with an
        # hour of the jump left, enough to time out the release of the sandbox in flight.
        await temporal_env.sleep(timedelta(hours=24))
        # Watched on the executor, not by querying the workflow: a query right after a day of
        # skipped timers can outlast its deadline on a loaded CI runner.
        for _ in range(600):
            if first in executor.cancelled:
                break
            await asyncio.sleep(0.1)
        assert first in executor.cancelled, "past the bound, the suspended sandbox is released"

        await _answer(handle, setup)
        await _wait_state(handle, "awaiting_spec_approval")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    assert executor.resumed == []
    assert await _runs(setup) == 2, "past the bound, the answer replays the stage: a second run"
    # The test server once logged "invalid history builder state for action" during this test on
    # CI (#492): a replay of the full history says the workflow itself is deterministic here.
    await Replayer(workflows=all_workflows()).replay_workflow(history)


async def test_without_the_capability_nothing_is_suspended(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Every other executor: the interpreter asks, is told no, and does nothing new."""
    await use_workflow(setup)
    executor = setup.adapters.executor
    scripted(setup.adapters, QUESTION, refine_result("spec"))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "the question is asked", lambda s: s["pending_request"])
        await _answer(handle, setup)
        await _wait_state(handle, "awaiting_spec_approval")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
    assert executor.suspended == [] and executor.resumed == []
    assert await _runs(setup) == 2


async def _work_item_totals(setup: Fixture) -> dict[str, Any]:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        return dict(item.totals or {})


async def _close_the_model(setup: Fixture, how: str) -> None:
    if how == "data policy":
        await data_policy(setup, "enforce")
        return
    from sqlalchemy import delete, update
    from tranibor_api.db.models import ModelCatalogueRow
    from tranibor_api.db.models.gateway import ModelCatalogueGrantRow
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        if how == "grant removed":
            await session.execute(delete(ModelCatalogueGrantRow))
        elif how == "disabled":
            await session.execute(
                update(ModelCatalogueRow).where(ModelCatalogueRow.model_name == MODEL).values(enabled=False)
            )


@pytest.mark.parametrize(
    ("how", "sentence"),
    [
        ("grant removed", f"the model `{MODEL}` is disabled"),
        ("disabled", f"the model `{MODEL}` is disabled"),
        ("data policy", f"The model `{MODEL}` may not be used with internal data"),
    ],
)
async def test_a_model_closed_during_the_wait_does_not_resume_the_run(
    setup: Fixture, temporal_env: Any, worker_factory: Any, how: str, sentence: str
) -> None:
    """The wait may last days: the answer mints no key for a model closed meanwhile, the sandbox is destroyed
    and the work item waits for a person, with the reason (ADR 0384)."""
    await use_workflow(setup)
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    granted = ["here"] if how == "grant removed" else []
    await catalogue_model(setup, *granted, enabled=not granted)
    executor = _can_suspend(setup)
    scripted(setup.adapters, QUESTION, refine_result("spec"))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "the question is asked", lambda s: s["pending_request"])
        (first,) = [spec.run_id for spec in executor.started]
        assert (await _run_row(setup)).model == MODEL
        minted = set(setup.adapters.gateway.keys)

        await _close_the_model(setup, how)
        await _answer(handle, setup)
        told: list[Any] = []
        for _ in range(600):
            told = [d for d in await requests_of(setup) if sentence in str(d.payload.get("question"))]
            if told:
                break
            await asyncio.sleep(0.1)
        assert len(told) == 1, "the person reads why"
        await _wait_state(handle, "needs_human")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    assert executor.resumed == [] and len(executor.started) == 1, "nothing ran on the closed model"
    assert first in executor.cancelled, "the sandbox does not wait for its bound"
    assert set(setup.adapters.gateway.keys) == minted, "no key was minted for it"
    await Replayer(workflows=all_workflows()).replay_workflow(history)


@pytest.mark.parametrize("how", ["granted", "enabled"])
async def test_a_model_still_open_resumes_the_run(
    setup: Fixture, temporal_env: Any, worker_factory: Any, how: str
) -> None:
    await use_workflow(setup)
    await catalogue_model(setup, *(["here"] if how == "granted" else []), enabled=how == "enabled")
    executor = _can_suspend(setup)
    scripted(setup.adapters, QUESTION, refine_result("spec"))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "the question is asked", lambda s: s["pending_request"])
        (first,) = [spec.run_id for spec in executor.started]
        await _answer(handle, setup)
        await _wait_state(handle, "awaiting_spec_approval")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
    assert executor.resumed == [first] and len(executor.started) == 1
