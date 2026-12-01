"""S89-17 (ADR 0240 §6): a run queued at its start is awaited for its queue bound, on top of its budget.

`await_run` closes a run that waited in the queue past its bound (`QUEUE_MAX_MINUTES`, six hours) as
`queue_timeout`, and withdraws an offer to a person's runner at it. The interpreter gave the activity its
budget's time only (`max_minutes` + 20 an attempt, + 90 in all): an offer to a laptop asleep longer than that
ended with the activity's timeout, the interpreter failed and the run was closed `cancelled`, never at its
bound. Behind the `await-run-covers-its-queue` marker a run queued at its start is given its queue bound on
top of its budget. A history recorded before the marker replays unchanged: the marker is not in it, and its
`await_run` keeps the timeouts it was scheduled with.

The run here is a personal space's, placed on its owner's runner and offered over the real port
(`DatabaseRunOffers`): unclaimed, it is queued at its start."""

from __future__ import annotations

import asyncio
import base64
import json
import pathlib
import time
from datetime import timedelta
from typing import Any

import pytest
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history
from .kits.personal_runner import ada_s_space_and_runner
from .test_interpreter import start

pytestmark = pytest.mark.asyncio

ROOT = pathlib.Path(__file__).resolve().parents[3]
HISTORIES = ROOT / "tests" / "replay" / "histories"
#: The marker, by its id: a patch id is never renamed, and a history holds it by this name.
MARKER = "await-run-covers-its-queue"
WITH_THE_MARKER = "wi-queued-run-awaited-to-its-bound-S89-17.json"
BEFORE_THE_MARKER = "wi-queued-run-awaited-to-its-bound-before-the-marker-S89-17.json"


def _record(name: str, history: Any) -> None:
    if recording_history():
        target = HISTORIES / name
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def _queued_run(setup: Fixture, *, timeout: float = 60) -> str:
    """The id of the work item's run, once its start left it queued for its owner's runner."""
    from sqlalchemy import select
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        async with session_scope() as session:
            queued = (
                (
                    await session.execute(
                        select(Run.id).where(
                            Run.work_item_id == setup.work_item_id,
                            Run.status == "queued",
                            Run.executor_ref.is_not(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
        if queued:
            return str(queued[0])
        await asyncio.sleep(0.1)
    raise AssertionError("no run of the work item was queued for its owner's runner")


async def _queued_and_stopped(setup: Fixture, temporal_env: Any, worker_factory: Any) -> Any:
    """Start the work item's workflow on Ada's runner, wait until its run is queued and `await_run` scheduled,
    and return the workflow's history, ended there. A `stop` would wait for the stage's run, which waits for
    a runner nobody runs: the workflow is terminated instead, which changes nothing it scheduled."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_api.services.outpost_run_offers import DatabaseRunOffers

    await use_workflow(setup)
    await ada_s_space_and_runner(setup)
    setup.adapters.executor = OutpostRunExecutor(DatabaseRunOffers())
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _queued_run(setup)
        deadline = time.monotonic() + 60
        while not _await_run_timeouts(json.loads((await handle.fetch_history()).to_json())["events"]):
            assert time.monotonic() < deadline, "`await_run` was never scheduled"
            await asyncio.sleep(0.1)
        await handle.terminate("the test has what it came for: the wait as it was scheduled")
        return await handle.fetch_history()


def _await_run_timeouts(events: list[dict[str, Any]]) -> list[tuple[timedelta, timedelta]]:
    """`(start_to_close, schedule_to_close)` of each `await_run` the history scheduled."""

    def seconds(value: str) -> timedelta:
        return timedelta(seconds=float(value.removesuffix("s")))

    return [
        (seconds(attributes["startToCloseTimeout"]), seconds(attributes["scheduleToCloseTimeout"]))
        for event in events
        if event["eventType"] == "EVENT_TYPE_ACTIVITY_TASK_SCHEDULED"
        and (attributes := event["activityTaskScheduledEventAttributes"])["activityType"]["name"]
        == "await_run"
    ]


def _markers(events: list[dict[str, Any]]) -> set[str]:
    return {
        json.loads(base64.b64decode(payload["data"]))["id"]
        for event in events
        if event["eventType"] == "EVENT_TYPE_MARKER_RECORDED"
        for payload in event["markerRecordedEventAttributes"]["details"]
        .get("patch-data", {})
        .get("payloads", [])
    }


def _max_minutes(events: list[dict[str, Any]]) -> int:
    """The stage's budget, as `await_run` was given it (`timeout_minutes` is its `max_minutes` + 10)."""
    [payload] = [
        json.loads(
            base64.b64decode(event["activityTaskScheduledEventAttributes"]["input"]["payloads"][0]["data"])
        )
        for event in events
        if event["eventType"] == "EVENT_TYPE_ACTIVITY_TASK_SCHEDULED"
        and event["activityTaskScheduledEventAttributes"]["activityType"]["name"] == "await_run"
    ]
    return int(payload["timeout_minutes"]) - 10


async def test_a_run_queued_at_its_start_is_awaited_to_its_queue_bound(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The offer waits for Ada's runner: `await_run` is scheduled with the queue bound on top of the budget,
    each attempt and all of them, so the activity, not Temporal, ends the wait at the bound."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.activities.execution import QUEUE_MAX_MINUTES
    from tranibor_orchestrator.extension_parts import all_workflows

    history = await _queued_and_stopped(setup, temporal_env, worker_factory)

    events = json.loads(history.to_json())["events"]
    budget = _max_minutes(events)
    assert _await_run_timeouts(events) == [
        (
            timedelta(minutes=budget + 20 + QUEUE_MAX_MINUTES),
            timedelta(minutes=budget + 90 + QUEUE_MAX_MINUTES),
        )
    ], "an offer to a sleeping laptop would end with the activity's timeout, before its queue bound"
    assert MARKER in _markers(events)
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    _record(WITH_THE_MARKER, history)


async def test_a_history_from_before_the_marker_replays_unchanged(
    setup: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Played as the code before the marker played it, the queued run's wait had its budget's time only.
    Replayed against the code of today, that history takes the same decisions: the marker is not in it, so
    the shorter timeouts are scheduled again."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows
    from tranibor_orchestrator.workflows import interpreter

    real = interpreter.workflow.patched
    monkeypatch.setattr(
        interpreter.workflow, "patched", lambda marker: False if marker == MARKER else real(marker)
    )
    history = await _queued_and_stopped(setup, temporal_env, worker_factory)
    monkeypatch.undo()
    assert interpreter.workflow.patched is real

    events = json.loads(history.to_json())["events"]
    budget = _max_minutes(events)
    assert _await_run_timeouts(events) == [(timedelta(minutes=budget + 20), timedelta(minutes=budget + 90))]
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    _record(BEFORE_THE_MARKER, history)
    assert interpreter.AWAIT_RUN_COVERS_ITS_QUEUE == MARKER


@pytest.mark.parametrize(("name", "markers"), [(WITH_THE_MARKER, {MARKER}), (BEFORE_THE_MARKER, set())])
async def test_the_archived_histories_are_what_they_say(name: str, markers: set[str]) -> None:
    """`tests/replay/test_replay.py` replays both archived histories against the code of today. Each is what
    its name says: the one recorded with the marker asked it and gave the queued run's wait its bound; the
    one recorded before it never asked it."""
    from tranibor_orchestrator.activities.execution import QUEUE_MAX_MINUTES

    events = json.loads((HISTORIES / name).read_text(encoding="utf-8"))["events"]
    budget = _max_minutes(events)
    extra = QUEUE_MAX_MINUTES if markers else 0
    assert _markers(events) & {MARKER} == markers
    assert _await_run_timeouts(events) == [
        (timedelta(minutes=budget + 20 + extra), timedelta(minutes=budget + 90 + extra))
    ]
