"""A renewed history keeps what a person asked (the pause, a decision not played yet, a rerun): the
interpreter's next execution was started from a reduced state, and a paused work item went on alone."""

from __future__ import annotations

import asyncio
from collections import deque
from typing import Any

import pytest
from tranibor_contracts import StageInput, StageResult
from tranibor_orchestrator.workflows.interpreter import WorkflowInterpreter
from tranibor_orchestrator.workflows.interpreter_parts import carried
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, refine_result
from .test_interpreter import _wait_state

pytestmark = pytest.mark.asyncio


async def test_every_attribute_is_carried_or_left_behind_with_a_reason() -> None:
    """A new attribute must say which it is."""
    named = {
        *carried.CARRIED_AS_IS,
        *carried.CARRIED_QUEUES,
        *carried.CARRIED_OTHER,
        *carried.IN_THE_INPUT,
        *carried.LEFT_BEHIND,
    }
    assert set(vars(WorkflowInterpreter({}))) == named


async def test_what_is_carried_comes_back() -> None:
    before = WorkflowInterpreter({})
    before.paused = True
    before.rerun_requested = True
    before.decisions = deque([{"kind": "approval"}])
    before.platform_retries["t"] = 2
    before.to_the_platform = {"t"}
    after = WorkflowInterpreter({})
    after._restore_carried(before._carried())
    assert vars(after) == vars(before)
    assert WorkflowInterpreter({})._carried() == {}, "a fresh interpreter hands nothing"


async def test_a_paused_work_item_stays_paused_across_the_renewal(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    await use_workflow(setup)
    running, release = asyncio.Event(), asyncio.Event()

    async def run(stage_input: StageInput) -> StageResult:
        running.set()
        await release.wait()
        return refine_result("spec")

    setup.adapters.executor.handler = run
    async with worker_factory():
        handle = await temporal_env.client.start_workflow(
            "WorkflowInterpreter",
            {
                "project_id": setup.project_id,
                "project_slug": setup.project_slug,
                "work_item_id": setup.work_item_id,
                "tracker_key": setup.tracker_key,
                "history_threshold": 1,
            },
            id=f"wi-{setup.project_slug}-123",
            task_queue="test",
        )
        first = handle.first_execution_run_id
        await asyncio.wait_for(running.wait(), 30)
        await handle.signal("control", {"action": "pause"})
        release.set()
        await _wait_state(handle, "awaiting_spec_approval")
        latest = temporal_env.client.get_workflow_handle(handle.id)
        for _ in range(100):  # the renewal follows the state's mirror
            if (await latest.describe()).run_id != first:
                break
            await asyncio.sleep(0.1)
        assert (await latest.describe()).run_id != first, "the history was renewed"
        assert (await latest.query("status"))["paused"] is True
        await latest.signal("control", {"action": "stop"})
        await latest.result()
