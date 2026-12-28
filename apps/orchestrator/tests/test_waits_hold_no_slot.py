# SPDX-License-Identifier: Apache-2.0
"""A run that is followed takes no slot of the activities that start the others (ADR 0371).

`await_run` follows a run from its start to its end, up to six hours of queue included, and it took one of the
`executor` queue's activity slots for all of it. As many waiting runs as slots, and no run of any project was
prepared, started, stopped or closed.

The workers here are the product's (`worker.build_workers`), with two activity slots per queue; the
activities, the interpreter and the database are the real ones, the executor is a fake that queues. The other
tests play a release's rollout and its rollback: whichever half is older, a run is followed, and started once.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import pathlib
import time
from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from typing import Any

import pytest
from temporalio.worker import Replayer
from tranibor_testkit.interpreter import runs, wait_state, wait_until
from tranibor_testkit.temporal_dev import start_local_dev_server

from .conftest import Fixture, recording_history
from .kits.stopped_run import stop_as_the_api_does
from .kits.waiting_runs import QueuedRuns, another_work_item, interpreted, scheduled_on

pytestmark = pytest.mark.asyncio

SLOTS = 2
QUEUES = ["orchestrator", "executor", "tracker", "memory"]
WAITS = "executor-wait"
HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
HISTORY = "wi-followed-on-the-queue-of-the-waits-ADR-0371.json"


@contextlib.asynccontextmanager
async def _product_workers(client: Any, *, without: str = "") -> AsyncIterator[None]:
    """The product's workers; `without` a queue, as a release that does not know it."""
    from tranibor_orchestrator.config import get_settings
    from tranibor_orchestrator.testing import set_deadlock_seconds
    from tranibor_orchestrator.worker import build_workers

    async with contextlib.AsyncExitStack() as stack:
        for worker in build_workers(client, QUEUES, get_settings()):
            if worker.task_queue != without:
                set_deadlock_seconds(worker, 10)
                await stack.enter_async_context(worker)
        yield


@pytest.fixture(autouse=True)
def two_slots(monkeypatch: pytest.MonkeyPatch, setup: Fixture) -> None:
    from tranibor_orchestrator.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_WORKER_MAX_CONCURRENT_ACTIVITIES", str(SLOTS))
    monkeypatch.setenv("TRANIBOR_WORKER_GRACEFUL_SHUTDOWN_S", "0")
    monkeypatch.setenv("TRANIBOR_HEARTBEAT_SECONDS", "60")
    reset_settings_cache()


@pytest.fixture
async def temporal_server() -> AsyncIterator[Any]:
    server = await start_local_dev_server()
    yield server
    await server.shutdown()


async def _until(what: str, seen: Callable[[], Any], timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    while not await seen():
        assert time.monotonic() < deadline, what
        await asyncio.sleep(0.1)


async def _follows(handle: Any, times: int = 1) -> bool:
    return len(scheduled_on(await handle.fetch_history(), "await_run")) >= times


async def test_a_project_s_run_starts_while_as_many_runs_wait_as_there_are_slots(
    setup: Fixture, temporal_env: Any
) -> None:
    """As many runs of one project wait for the executor as its worker has slots: another project's work item
    has its run prepared, started, followed and closed all the same, and a person's stop of a run that waits
    is carried out."""
    executor = QueuedRuns(waits_for={setup.project_slug})
    setup.adapters.executor = executor
    waiting = [setup, *[await another_work_item(setup, number) for number in range(2, SLOTS + 1)]]
    other = await another_work_item(setup, 9, project="warehouse")
    handles = []
    async with _product_workers(temporal_env.client):
        try:
            for item in waiting:
                handles.append(await interpreted(temporal_env, item))
            for handle in handles:
                await _until("the first runs never waited", lambda handle=handle: _follows(handle))

            handles.append(await interpreted(temporal_env, other))
            await wait_until(
                handles[-1],
                "the other project's stage ran",
                lambda s: s["state"].startswith("awaiting_"),
                timeout=30,
            )
            assert [spec.project_slug for spec in executor.started][SLOTS:] == ["warehouse"]

            run_id = (await handles[0].query("status"))["current_run"]
            await stop_as_the_api_does(run_id, "not today")
            await wait_state(handles[0], "needs_human", timeout=30)
        finally:
            for handle in handles:
                await handle.terminate("the test has what it came for")


async def _played_to_its_end(handle: Any) -> Any:
    await wait_until(handle, "the stage ran", lambda s: s["state"].startswith("awaiting_"), timeout=60)
    await handle.signal("control", {"action": "stop"})
    await handle.result()
    return await handle.fetch_history()


async def test_its_history_replays_in_this_release_and_in_the_one_before(
    setup: Fixture, temporal_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run is started on `executor` and followed beside it. The release before schedules the wait on
    `executor` whatever the start answers: it replays this history too, so an interpreter goes on wherever
    its next task lands while both releases run."""
    from tranibor_orchestrator.extension_parts import all_workflows
    from tranibor_orchestrator.workflows.interpreter_parts import stages

    setup.adapters.executor = QueuedRuns()
    async with _product_workers(temporal_env.client):
        history = await _played_to_its_end(await interpreted(temporal_env, setup))
    assert scheduled_on(history, "start_run") == ["executor"]
    assert scheduled_on(history, "await_run") == [WAITS]
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    monkeypatch.setattr(stages, "where_it_waits", lambda started: {})
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / HISTORY
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_during_a_rollout_a_run_started_by_the_former_executor_is_followed_on_its_queue(
    setup: Fixture, temporal_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The interpreter's workers are new and the executor's are not yet: those answer no queue and serve none
    beside theirs."""
    from tranibor_orchestrator.activities import execution

    setup.adapters.executor = QueuedRuns()
    monkeypatch.setattr(execution, "followed_on_its_queue", dict)
    async with _product_workers(temporal_env.client, without=WAITS):
        history = await _played_to_its_end(await interpreted(temporal_env, setup))
    assert scheduled_on(history, "await_run") == ["executor"]


async def test_after_a_rollback_a_run_that_waited_is_followed_and_not_started_again(
    setup: Fixture, temporal_server: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everything goes back to the release before while a run waits: nobody serves the queue it is followed
    on. Past `FOLLOWED_WITHIN` the interpreter, that release's own, follows it on `executor`.

    On Temporal's own server: the one that skips time does not bound how long a retry waits for a worker."""
    from tranibor_orchestrator.activities import execution
    from tranibor_orchestrator.config import reset_settings_cache
    from tranibor_orchestrator.workflows.interpreter_parts import outage, stages

    monkeypatch.setenv("TRANIBOR_HEARTBEAT_SECONDS", "2")
    reset_settings_cache()
    monkeypatch.setattr(stages, "FOLLOWED_WITHIN", timedelta(seconds=3))
    monkeypatch.setattr(outage, "FIRST_DELAY", timedelta(seconds=1))
    executor = QueuedRuns(waits_for={setup.project_slug})
    setup.adapters.executor = executor
    async with _product_workers(temporal_server.client):
        handle = await interpreted(temporal_server, setup)
        await _until("the run never waited", lambda: _follows(handle))
        await asyncio.sleep(1)  # taken by a worker, which now stops
    (run_id,) = [spec.run_id for spec in executor.started]
    monkeypatch.setattr(execution, "followed_on_its_queue", dict)
    monkeypatch.setattr(stages, "where_it_waits", lambda started: {})
    async with _product_workers(temporal_server.client, without=WAITS):
        await _until("nobody follows the run any more", lambda: _follows(handle, 2))
        executor.admits(run_id)
        await _until("the wait does not see the end", lambda: _past_the_stage(handle), timeout=90)
        history = await _played_to_its_end(handle)
    assert scheduled_on(history, "await_run") == [WAITS, "executor"]
    assert executor.start_calls_by_run == {run_id: 1} and await runs(setup) == 1


async def _past_the_stage(handle: Any) -> bool:
    return bool(scheduled_on(await handle.fetch_history(), "record_run_outcome"))


async def test_a_wait_no_worker_takes_comes_back_to_the_executor_s_queue(
    setup: Fixture, temporal_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The executor's workers alone went back, or none has a place for one more wait: this release's
    interpreter does not ask the same queue again."""
    from tranibor_orchestrator.workflows.interpreter_parts import outage, stages

    monkeypatch.setattr(stages, "FOLLOWED_WITHIN", timedelta(seconds=2))
    monkeypatch.setattr(outage, "FIRST_DELAY", timedelta(seconds=1))
    setup.adapters.executor = QueuedRuns()
    async with _product_workers(temporal_env.client, without=WAITS):
        history = await _played_to_its_end(await interpreted(temporal_env, setup))
    assert scheduled_on(history, "await_run") == [WAITS, "executor"]
    assert await runs(setup) == 1


async def test_a_run_in_the_queue_is_read_less_often_than_one_at_work(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_core.domain import ExecStatus
    from tranibor_orchestrator.activities import execution

    executor = setup.adapters.executor = QueuedRuns()
    async with session_scope(orgs="*") as session:
        run = Run(
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id="t-refine",
            stage_role="refine",
            attempt=1,
            status="queued",
            executor_kind="fake",
            executor_ref="fake-1",
        )
        session.add(run)
        await session.flush()
        run_id = run.id
    read_every: list[float] = []

    async def slept(run_id: str, interval: float, every: float) -> float:
        read_every.append(every)
        executor.statuses[run_id] = ExecStatus(state="running" if len(read_every) < 2 else "failed")
        return interval

    monkeypatch.setattr(execution, "_until_a_result", slept)
    executor.statuses[run_id] = ExecStatus(state="pending", message="2 of 2 agents run")
    await execution.await_run({"project_id": setup.project_id, "run_id": run_id})
    assert read_every == [5.0, 1.0], "in the queue, then at work"

    assert execution._result_pace(30.0, waits=True) == 30.0, "a slower read asked for stays slower"
    assert execution._result_pace(0, waits=True) == 0, "no read stays no read"
