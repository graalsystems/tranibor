"""A run the platform failed before its agent started is no attempt of its step (#3233).

Production, 0.32.9, 2026-12-17: the platform's database restarted while a triage run asked for its egress
token. The API answered 500, the runner exited 1, and the run counted as the step's second and last attempt:
the work item went to a person, through no fault of the agent. The runner now tries its start-up calls again
for about a minute, then exits `PLATFORM_UNAVAILABLE`; `await_run` closes such a run `platform_error`; and
behind the `platform-error-gives-the-attempt-back` marker the interpreter gives the attempt back and runs the
stage again, at most `PLATFORM_RETRIES` times, its timeline saying "platform error, retried".
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

import pytest
from tranibor_contracts import ExecutorKind, StageInput, StageResult, StageStatus
from tranibor_core.domain import ExecRef, ExecStatus, StageJobSpec
from tranibor_core.exit_codes import PLATFORM_ERROR, Exit
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history, refine_result
from .test_interpreter import _runs, _wait_state, start
from .test_result_from_journal import _started_run
from .test_subscription_never_retries import _asked, _state_reasons

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
#: The marker, by its id: a patch id is never renamed, and a history holds it by this name.
MARKER = "platform-error-gives-the-attempt-back"
#: The archived history: one failure of the agent, one platform error, then the stage done.
ARCHIVED = "wi-platform-error-retried-3233.json"


def platform_error() -> StageResult:
    """What `await_run` records for a runner that exited `PLATFORM_UNAVAILABLE`."""
    return StageResult(
        status=StageStatus.FAILED,
        reason=PLATFORM_ERROR,
        summary="runner exited with 35 (Error: the platform's internal API did not answer before the agent "
        "started)",
    )


def runs_end(setup: Fixture, *results: StageResult) -> list[str]:
    """Each run the fake executor starts ends with the next of `results`, the last one repeated."""
    started: list[str] = []

    async def run(stage_input: StageInput) -> StageResult:
        started.append(stage_input.run_id)
        return results[min(len(started), len(results)) - 1]

    setup.adapters.executor.handler = run
    return started


async def test_a_platform_error_does_not_use_up_the_step_s_attempts(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """`t-refine` allows two attempts. The agent fails once on its own, then a run fails on the platform's
    error before its agent starts: without the marker that was the second and last attempt, and the work item
    went to a person. Now the stage runs a third time and its spec waits for approval."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    await use_workflow(setup)
    broke = StageResult(status=StageStatus.FAILED, reason="tests_failed", summary="the agent broke the tests")
    started = runs_end(setup, broke, platform_error(), refine_result("spec"))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "awaiting_spec_approval")
        assert await _runs(setup) == 3 and len(started) == 3
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    events = json.loads(history.to_json())["events"]
    assert MARKER in _asked(events)
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / ARCHIVED
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_a_platform_that_stays_down_ends_in_the_step_s_own_escalation(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Every run fails on the platform's error: three are given back, then they count as attempts, and the
    work item goes to a person as a failing stage does. Never a loop of runs."""
    from tranibor_orchestrator.workflows.interpreter import PLATFORM_RETRIES

    await use_workflow(setup)
    started = runs_end(setup, platform_error())
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await handle.signal("control", {"action": "stop"})
        await handle.result()

    assert PLATFORM_RETRIES == 3
    assert len(started) == PLATFORM_RETRIES + 2, "three given back, then the step's two attempts"
    # The test's own stop ends it in the abandon state, with its own reason (ADR 0308 §6): the escalation is
    # the move before it.
    *before, stop = await _state_reasons(setup)
    assert stop == "stopped"
    assert before[-1] == PLATFORM_ERROR, "the escalation says why"


async def test_another_failure_still_counts(setup: Fixture, temporal_env: Any, worker_factory: Any) -> None:
    """Only the platform's own error gives an attempt back: two failures of the agent park the work item."""
    await use_workflow(setup)
    started = runs_end(setup, StageResult(status=StageStatus.FAILED, reason="failed", summary="run failed"))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await handle.signal("control", {"action": "stop"})
        await handle.result()
    assert len(started) == 2


async def test_the_archived_history_is_what_it_says() -> None:
    """`tests/replay/test_replay.py` replays it against the code of today: it asked the marker, and ran the
    stage three times for two attempts."""
    events = json.loads((HISTORIES / ARCHIVED).read_text(encoding="utf-8"))["events"]
    started = [
        event
        for event in events
        if event["eventType"] == "EVENT_TYPE_ACTIVITY_TASK_SCHEDULED"
        and event["activityTaskScheduledEventAttributes"]["activityType"]["name"] == "start_run"
    ]
    assert MARKER in _asked(events) and len(started) == 3


class _FailedExecutor:
    """A Job whose runner container exited with `code`, and left no result."""

    kind = ExecutorKind.AGENT_SANDBOX
    capabilities: frozenset[str] = frozenset()

    def __init__(self, code: int) -> None:
        self.code = code

    async def start(self, spec: StageJobSpec) -> ExecRef:
        return ExecRef(
            kind=self.kind, name=f"run-{spec.run_id}", namespace=spec.namespace, run_id=spec.run_id
        )

    async def status(self, ref: ExecRef) -> ExecStatus:
        return ExecStatus(state="failed", exit_code=self.code, message=f"runner exited with {self.code}")

    async def cancel(self, ref: ExecRef) -> None:
        return None

    async def logs(self, ref: ExecRef) -> Any:
        if False:
            yield ""


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        (int(Exit.PLATFORM_UNAVAILABLE), PLATFORM_ERROR),
        (int(Exit.CLONE_UNREACHABLE), PLATFORM_ERROR),
        (int(Exit.CLONE_FAILED), "failed"),
        (1, "failed"),
    ],
)
async def test_await_run_tells_a_platform_error_from_a_failure(
    setup: Fixture, code: int, reason: str
) -> None:
    """The runner's exit code says the platform never answered: the run is closed `platform_error`. Any
    other exit is the run's own failure, as before."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import stage as activities

    setup.adapters.executor = _FailedExecutor(code)
    run_id = await _started_run(setup)
    outcome = await activities.await_run(
        {"project_id": setup.project_id, "run_id": run_id, "timeout_minutes": 0.05, "poll_seconds": 0.01}
    )
    result = StageResult.model_validate(outcome["result"])
    assert result.status is StageStatus.FAILED and result.reason == reason
    # The journey map shows each run's summary: there, the platform's error says it was retried.
    assert result.summary.startswith("platform error, retried") is (reason == PLATFORM_ERROR), result.summary
    assert f"runner exited with {code}" in result.summary
    assert ("repository's host could not be reached" in result.summary) is (code == Exit.CLONE_UNREACHABLE)
    async with session_scope() as session:
        row = await session.get(Run, run_id)
        assert row is not None and (row.result or {}).get("reason") == reason
