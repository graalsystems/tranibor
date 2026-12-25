"""A `MemoryIngestion` cycle that fails does not end the loop: the next cycle tries again.

On prod on 2026-12-10, Ecphoria timed out once for six projects at the same minute: each `ingest_sources`
spent its three attempts, the error went up through the workflow and the six loops FAILED. Nothing starts
a failed loop again but the orchestrator worker's next start, so those projects learned nothing until a
person restarted it. The failure is recorded where people see it (`memory_ingestions`); the loop waits
for its next cycle instead.

Both histories replay (`tests/replay`): the loop that failed (before `memory-loop-survives-a-failed-cycle`)
and the loop that carried on.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from temporalio import activity
from temporalio.exceptions import ApplicationError

HISTORIES = Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
BEFORE = HISTORIES / "memory-ingestion-failed-cycle-ended-the-loop.json"
AFTER = HISTORIES / "memory-ingestion-failed-cycle-carries-on.json"
WORKFLOW_ID = "mem-replay-failed-cycle"
PAYLOAD = {"project_slug": "replay", "sources": ["closed_issues"], "max_cycles": 2}


async def play() -> tuple[str, dict[str, list[Any]], Any]:
    """Two cycles, the first refused by the memory backend: how the first run ended, what the activity was
    asked, and the first run's history."""
    from temporalio.api.enums.v1 import EventType
    from temporalio.client import WorkflowContinuedAsNewError, WorkflowFailureError
    from tranibor_orchestrator.testing import wait_for_event, workers_by_queue
    from tranibor_orchestrator.workflows.memory import MemoryIngestion
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    asked: dict[str, list[Any]] = {"ingest": []}

    @activity.defn(name="ingest_sources")
    async def ingest_sources(payload: dict[str, Any]) -> dict[str, Any]:
        # The run that continues this one cycles until its stop signal arrives: its cycles are not counted.
        run_id = activity.info().workflow_run_id
        if asked.setdefault("first_run", [run_id]) != [run_id]:
            return {"facts": 0}
        asked["ingest"].append(payload)
        if len(asked["ingest"]) == 1:
            raise ApplicationError("ReadTimeout", type="ReadTimeout", non_retryable=True)
        return {"facts": 3}

    environment = await start_time_skipping_server()
    try:
        async with workers_by_queue(
            environment.client, activities=[ingest_sources], workflows=[MemoryIngestion]
        ):
            handle = await environment.client.start_workflow(
                "MemoryIngestion", PAYLOAD, id=WORKFLOW_ID, task_queue="test"
            )
            await wait_for_event(handle, EventType.EVENT_TYPE_TIMER_STARTED)
            await handle.signal("reimport", {"sources": ["adr"]})
            ended = "completed"
            try:
                await handle.result(follow_runs=False)  # time skips: the second cycle comes on its timer
            except WorkflowContinuedAsNewError:
                ended = "continued_as_new"
            except WorkflowFailureError:
                ended = "failed"
            first = environment.client.get_workflow_handle(WORKFLOW_ID, run_id=handle.first_execution_run_id)
            history = await first.fetch_history()
            if ended == "continued_as_new":
                await environment.client.get_workflow_handle(WORKFLOW_ID).signal("stop", {})
    finally:
        await environment.shutdown()
    return ended, asked, history


async def test_a_failed_cycle_leaves_the_loop_running_and_the_next_one_ingests() -> None:
    ended, asked, _ = await play()
    assert ended == "continued_as_new", "a failed loop learns nothing until the orchestrator worker restarts"
    assert [request["sources"] for request in asked["ingest"]] == [["adr"], ["closed_issues"]]


async def test_both_archived_histories_replay() -> None:
    from temporalio.api.enums.v1 import EventType
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    _, _, history = await play()
    replayer = Replayer(workflows=all_workflows())
    await replayer.replay_workflow(history)
    for path in (BEFORE, AFTER):
        archived = json.loads(path.read_text(encoding="utf-8"))
        await replayer.replay_workflow(WorkflowHistory.from_json(WORKFLOW_ID, archived))
    after = json.loads(AFTER.read_text(encoding="utf-8"))
    assert [EventType.Name(event.event_type) for event in history.events] == [
        event["eventType"] for event in after["events"]
    ], "the fresh run takes the archived path: a failed cycle, a timer, a second cycle, continued as new"


if __name__ == "__main__":  # `python -m` from the repository root: records the current path again
    import asyncio
    import sys

    async def _record(target: Path) -> None:
        import re

        _, _, history = await play()
        # A stack trace names the recording machine's paths, which the core may not carry (ADR 0157).
        target.write_text(re.sub(r'"stackTrace": "(?:[^"\\]|\\.)*"', '"stackTrace": ""', history.to_json()))

    asyncio.run(_record(BEFORE if "--before" in sys.argv else AFTER))
