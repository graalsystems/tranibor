"""S101-03 (ADR 0328): a run's outcome reaches its work item within seconds of the runner posting it.

Measured in production on 2026-12-17 (project `learning`, 129 runs from 10 to 18 December): the work item's
state changed 52 s after the run's `ended_at` at the median. 43 s of it were `await_run` waiting for its next
poll of the executor (`heartbeat_seconds`, 60 s), although the runner had posted its result; 9 s were the
activities that settle the run, one after the other. `await_run` now looks for the posted result every
`run_result_poll_seconds` (1 s) between two polls of the executor, and the run's diff is collected beside its
spend and outcome (marker `diff-collected-beside-the-spend`).

The run here posts its result through the API's own door (`POST /internal/runs/{id}/result`), as a runner
does, while its executor still says it runs: the executor's poll is left at its production pace, 60 s, so only
the read of the result can bring the outcome to the work item within the bound.
"""

from __future__ import annotations

import asyncio
import base64
import json
import pathlib
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
from tranibor_core.domain import ExecRef, ExecStatus, StageJobSpec
from tranibor_testkit.interpreter import start
from tranibor_testkit.interpreter import wait_state as _wait_state
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history, refine_result

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
#: The marker, by its id: a patch id is never renamed, and a history holds it by this name.
MARKER = "diff-collected-beside-the-spend"
HISTORY = "wi-diff-beside-the-spend-S101-03.json"
#: The story's bound on the time from a run's posted result to its work item's state change. Before S101-03
#: the same test waited for the executor's next poll, 60 s.
LAG_BOUND_S = 10.0


@pytest.fixture
def production_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    """The executor polled at production's pace, whatever the environment sets."""
    from tranibor_orchestrator.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_HEARTBEAT_SECONDS", "60")
    monkeypatch.delenv("TRANIBOR_RUN_RESULT_POLL_SECONDS", raising=False)
    reset_settings_cache()


@pytest.fixture
async def api(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    """The platform's API on the suite's database: the door a runner posts its result to."""
    import httpx

    monkeypatch.setenv("TRANIBOR_SESSION_SECRET", "test-session-secret-" + "x" * 32)
    from tranibor_api.config import reset_settings_cache as reset_api_settings
    from tranibor_api.main import create_app
    from tranibor_api.temporal import FakeTemporal, set_temporal

    reset_api_settings()
    set_temporal(FakeTemporal())
    yield httpx.ASGITransport(app=create_app())
    set_temporal(None)


def running_until_it_posts(setup: Fixture) -> dict[str, float]:
    """The fake executor's first run runs until its runner posts a result: no result of its own, and `running`
    whenever it is asked. Returns when the executor was last asked about it (`time.monotonic()`)."""
    executor = setup.adapters.executor
    real_start, real_status = executor.start, executor.status
    asked: dict[str, float] = {}

    async def start_and_keep_running(spec: StageJobSpec) -> ExecRef:
        first = not executor.started
        ref = await real_start(spec)
        if first:
            executor.results.pop(spec.run_id, None)
            executor.statuses[spec.run_id] = ExecStatus(state="running")
            asked["run"] = 0.0
            asked[spec.run_id] = 0.0
        return ref

    async def status(ref: ExecRef) -> ExecStatus:
        if ref.run_id in asked:
            asked[ref.run_id] = time.monotonic()
        return await real_status(ref)

    executor.start = start_and_keep_running
    executor.status = status
    return asked


async def _polled_once(setup: Fixture, asked: dict[str, float], *, timeout: float = 30) -> str:
    """The run's id, once `await_run` asked the executor about it: its next poll is a full interval away."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        started = setup.adapters.executor.started
        if started and asked.get(str(started[0].run_id)):
            return str(started[0].run_id)
        await asyncio.sleep(0.02)
    raise AssertionError("`await_run` never asked the executor about the run")


async def post_as_the_runner_does(transport: Any, setup: Fixture, run_id: str, result: Any) -> None:
    import httpx
    from tranibor_api.security import mint_run_token

    token = mint_run_token(
        run_id, project_slug=setup.project_slug, work_item_key=setup.tracker_key, ttl_minutes=30
    )
    async with httpx.AsyncClient(transport=transport, base_url="http://runner.test") as http:
        posted = await http.post(
            f"/api/v1/internal/runs/{run_id}/result",
            headers={"Authorization": f"Bearer {token}"},
            json=result.model_dump(mode="json", by_alias=True),
        )
    assert posted.status_code == 200 and posted.json()["status"] == "recorded", posted.text


async def _ended_and_moved(setup: Fixture, run_id: str, *, timeout: float) -> tuple[Any, Any]:
    """The run's `ended_at` (written by the result's door) and the time of the work item's state change after
    it (written by `mirror_state`, which the workflow's `status` precedes): the lag production measured."""
    from sqlalchemy import select
    from tranibor_api.db.models import Event, Run
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import EventType

    deadline = time.monotonic() + timeout
    while True:
        async with session_scope() as session:
            run = await session.get(Run, run_id)
            assert run is not None
            moved = (
                (
                    await session.execute(
                        select(Event.ts)
                        .where(
                            Event.work_item_id == setup.work_item_id,
                            Event.type == EventType.WORKITEM_STATE_CHANGED.value,
                        )
                        .order_by(Event.ts.desc())
                        .limit(1)
                    )
                )
                .scalars()
                .first()
            )
        if run.ended_at is not None and moved is not None and moved >= run.ended_at:
            return run.ended_at, moved
        assert time.monotonic() < deadline, f"no state change after the run ended ({run.ended_at})"
        await asyncio.sleep(0.05)


def _events(history: Any) -> list[dict[str, Any]]:
    return list(json.loads(history.to_json())["events"])


def _markers(events: list[dict[str, Any]]) -> set[str]:
    return {
        json.loads(base64.b64decode(payload["data"]))["id"]
        for event in events
        if event["eventType"] == "EVENT_TYPE_MARKER_RECORDED"
        for payload in event["markerRecordedEventAttributes"]["details"]
        .get("patch-data", {})
        .get("payloads", [])
    }


def _settling(events: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """The settling activities of the history's first run, in order: `("scheduled" | "completed", name)`."""
    names: dict[str, str] = {}
    order: list[tuple[str, str]] = []
    watched = {"collect_spend", "record_run_outcome", "collect_run_artifacts"}
    for event in events:
        kind = event["eventType"]
        if kind == "EVENT_TYPE_ACTIVITY_TASK_SCHEDULED":
            name = event["activityTaskScheduledEventAttributes"]["activityType"]["name"]
            names[event["eventId"]] = name
            if name in watched:
                order.append(("scheduled", name))
        elif kind == "EVENT_TYPE_ACTIVITY_TASK_COMPLETED":
            name = names[event["activityTaskCompletedEventAttributes"]["scheduledEventId"]]
            if name in watched:
                order.append(("completed", name))
        if len(order) == 2 * len(watched):
            break
    return order


def collected_beside_the_spend(events: list[dict[str, Any]]) -> bool:
    """The diff was scheduled before the spend and the outcome were both done: the three ran together."""
    order = _settling(events)
    return order.index(("scheduled", "collect_run_artifacts")) < order.index(
        ("completed", "record_run_outcome")
    )


async def test_a_posted_result_reaches_the_work_item_within_seconds(
    setup: Fixture, temporal_env: Any, worker_factory: Any, api: Any, production_poll: None
) -> None:
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    await use_workflow(setup)
    asked = running_until_it_posts(setup)
    async with worker_factory():
        handle = await start(temporal_env, setup)
        run_id = await _polled_once(setup, asked)
        posted_at = time.monotonic()
        await post_as_the_runner_does(api, setup, run_id, refine_result("spec v1"))
        ended, moved = await _ended_and_moved(setup, run_id, timeout=LAG_BOUND_S * 3)
        seen_after = time.monotonic() - posted_at
        await _wait_state(handle, "awaiting_spec_approval")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    lag = (moved - ended).total_seconds()
    assert lag < LAG_BOUND_S, f"the state changed {lag:.1f} s after the run's result was posted"
    assert seen_after < LAG_BOUND_S, f"the work item moved {seen_after:.1f} s after the post"
    assert time.monotonic() - asked[run_id] < 60, (
        "the executor's next poll came first: the bound proves nothing"
    )
    events = _events(history)
    assert MARKER in _markers(events)
    assert collected_beside_the_spend(events), _settling(events)
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / HISTORY
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_the_archived_history_is_what_it_says() -> None:
    """`tests/replay/test_replay.py` replays it against the code of today: recorded with the marker, its diff
    collected beside the spend; the histories recorded before it settle one activity after the other."""
    events = json.loads((HISTORIES / HISTORY).read_text(encoding="utf-8"))["events"]
    assert MARKER in _markers(events)
    assert collected_beside_the_spend(events), _settling(events)
    before = json.loads((HISTORIES / "wi-ticket-spend-S27-03.json").read_text(encoding="utf-8"))["events"]
    assert MARKER not in _markers(before)
    assert not collected_beside_the_spend(before), _settling(before)


async def test_the_result_is_read_between_two_polls_of_the_executor(setup: Fixture) -> None:
    """`_until_a_result`: back as soon as the run's row holds a result; a whole interval for a run without
    one, JSON `null` included (a resumed run's); a whole interval when the read is turned off."""
    from sqlalchemy import JSON, null
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.execution import _until_a_result

    async with session_scope() as session:
        for run_id, result in (("r-posted", {"status": "done", "summary": "ok"}), ("r-reset", JSON.NULL)):
            session.add(
                Run(
                    id=run_id,
                    work_item_id=setup.work_item_id,
                    project_id=setup.project_id,
                    stage_role="implement",
                    status="running",
                    stage_input={},
                    result=result,
                )
            )
        session.add(
            Run(
                id="r-running",
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="implement",
                status="running",
                stage_input={},
                result=null(),
            )
        )

    assert await _until_a_result("r-posted", 30.0, 0.05) == pytest.approx(0.05)
    assert await _until_a_result("r-running", 0.3, 0.05) == pytest.approx(0.3)
    assert await _until_a_result("r-reset", 0.3, 0.05) == pytest.approx(0.3)
    began = time.monotonic()
    assert await _until_a_result("r-posted", 0.2, 0) == 0.2
    assert time.monotonic() - began >= 0.2, "turned off, the read sleeps the whole interval"
