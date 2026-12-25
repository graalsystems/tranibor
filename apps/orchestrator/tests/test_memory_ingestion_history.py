"""`MemoryIngestion` (S47-23): one ingestion cycle of the project's sources, then the `stop` signal.
Its history replays (`tests/replay`), and the replay suite refuses a workflow that has none."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from temporalio import activity

HISTORY = (
    Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories" / "memory-ingestion-S47-23.json"
)
WORKFLOW_ID = "mem-replay"
PAYLOAD = {"project_slug": "replay", "sources": ["closed_issues", "adr"]}


async def play(payload: dict[str, Any] = PAYLOAD) -> tuple[dict[str, Any], dict[str, list[Any]], Any]:
    """The workflow against stub activities: its result, what each activity was asked, its history."""
    from temporalio.api.enums.v1 import EventType
    from tranibor_orchestrator.testing import wait_for_event, workers_by_queue
    from tranibor_orchestrator.workflows.memory import MemoryIngestion
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    asked: dict[str, list[Any]] = {"ingest": []}

    @activity.defn(name="ingest_sources")
    async def ingest_sources(payload: dict[str, Any]) -> dict[str, Any]:
        asked["ingest"].append(payload)
        return {"facts": 3}

    environment = await start_time_skipping_server()
    try:
        async with workers_by_queue(
            environment.client, activities=[ingest_sources], workflows=[MemoryIngestion]
        ):
            handle = await environment.client.start_workflow(
                "MemoryIngestion", payload, id=WORKFLOW_ID, task_queue="test"
            )
            # `stop` sent before the first task has run would be applied before `run` starts, and
            # the loop would run no cycle: it is sent once the loop waits on its first timer. The
            # test server's clock stands still until the result is awaited, so the timer does not
            # fire first: the signal ends the first wait, exactly one cycle runs, the loop ends.
            await wait_for_event(handle, EventType.EVENT_TYPE_TIMER_STARTED)
            await handle.signal("stop", {})
            result = await handle.result()
            history = await handle.fetch_history()
    finally:
        await environment.shutdown()
    return result, asked, history


async def test_one_cycle_ingests_the_sources_and_stop_ends_the_loop() -> None:
    result, asked, _ = await play()
    assert result == {"cycles": 1, "ingested": 3}
    assert asked["ingest"] == [{"project_slug": "replay", "sources": ["closed_issues", "adr"]}]


async def test_the_archived_history_replays() -> None:
    from temporalio.api.enums.v1 import EventType
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    _, _, history = await play()
    replayer = Replayer(workflows=all_workflows())
    await replayer.replay_workflow(history)
    archived = json.loads(HISTORY.read_text(encoding="utf-8"))
    await replayer.replay_workflow(WorkflowHistory.from_json(WORKFLOW_ID, archived))
    assert [EventType.Name(event.event_type) for event in history.events] == [
        event["eventType"] for event in archived["events"]
    ], "the fresh run takes the archived path: timer, `stop`, one ingestion, completion"


if __name__ == "__main__":  # `python -m` from the repository root: records the archived history again
    import asyncio

    async def _record() -> None:
        _, _, history = await play()
        HISTORY.write_text(history.to_json(), encoding="utf-8")

    asyncio.run(_record())


async def test_the_organisation_of_the_project_goes_to_every_cycle() -> None:
    """A slug alone may name a project in two organisations: the cycle loads it by its organisation."""
    _, asked, _ = await play({**PAYLOAD, "project_org_id": "org-1"})
    assert [request["project_org_id"] for request in asked["ingest"]] == ["org-1"]
    assert "org" not in asked["ingest"][0], "`org` would also make the loop post the weekly report"
