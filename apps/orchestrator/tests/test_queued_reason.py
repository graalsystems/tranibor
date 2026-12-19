"""A queued run keeps why it waits, and the console can say it (finding #3299).

The executor's `status()` says why a run waits for a slot. `start_run` wrote it once, in the `run.queued`
event, and `await_run` polled for hours without keeping it. The run's row now holds the latest message while
the run is queued, written when it changes and cleared when the run starts.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from tranibor_core.domain import ExecRef, ExecStatus

from .conftest import Fixture
from .test_queue_wait import RUNNING, _QueueingExecutor, _started

FIRST = "waiting for a slot (3 of 3 runner slots taken in the namespace; 2 queued before it)"
SECOND = "waiting for a slot (3 of 3 runner slots taken in the namespace; 1 queued before it)"


async def _reason_of(run_id: str) -> str | None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        return run.queued_reason


class _Watching(_QueueingExecutor):
    """Says one message per poll, and notes what the run's row held when it was asked."""

    def __init__(self, run_ids: list[str], *states: ExecStatus) -> None:
        super().__init__()
        self.states = list(states)
        self.run_ids = run_ids
        self.seen: list[str | None] = []

    async def status(self, ref: ExecRef) -> ExecStatus:
        if ref.run_id:
            self.seen.append(await _reason_of(ref.run_id))
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]


@pytest.mark.asyncio
async def test_the_executors_message_is_stored_updated_when_it_changes_and_cleared_at_start(
    setup: Fixture,
) -> None:
    from tranibor_orchestrator.activities import stage as activities

    queued = ExecStatus(state="pending", message=FIRST)
    moved = ExecStatus(state="pending", message=SECOND)
    executor = _Watching(
        [],
        queued,  # start_run asks
        queued,  # poll 1
        moved,  # poll 2: the message changed
        moved,  # poll 3: the same
        RUNNING,  # poll 4: admitted
        ExecStatus(state="succeeded"),
    )
    run_id = await _started(setup, executor)
    assert await _reason_of(run_id) == FIRST, "written when the run is queued at its start"

    await activities.await_run(
        {"project_id": setup.project_id, "run_id": run_id, "timeout_minutes": 10, "poll_seconds": 0.01}
    )

    # What the row held when each status call began: nothing before the start wrote it, then the executor's
    # first message, then its second once it changed, and nothing again once the run was admitted.
    seen = [
        reason
        for index, reason in enumerate(executor.seen)
        if index == 0 or reason != executor.seen[index - 1]
    ]
    assert seen == [None, FIRST, SECOND, None], executor.seen
    assert await _reason_of(run_id) is None, "the run started: it waits for nothing"


def _run(status: str, reason: str | None) -> Any:
    return SimpleNamespace(status=status, queued_reason=reason)


def test_a_poll_that_says_the_same_thing_writes_nothing() -> None:
    from tranibor_orchestrator.activities.execution import keep_the_queue_reason

    run = _run("queued", FIRST)
    assert keep_the_queue_reason(run, ExecStatus(state="pending", message=FIRST)) is False
    assert keep_the_queue_reason(run, ExecStatus(state="pending", message=SECOND)) is True
    assert run.queued_reason == SECOND
    assert keep_the_queue_reason(run, ExecStatus(state="pending", message=SECOND)) is False


def test_a_poll_without_a_message_keeps_the_last_one() -> None:
    from tranibor_orchestrator.activities.execution import keep_the_queue_reason

    run = _run("queued", FIRST)
    assert keep_the_queue_reason(run, ExecStatus(state="pending", message="")) is False
    assert run.queued_reason == FIRST


def test_a_run_that_is_not_queued_holds_no_message() -> None:
    from tranibor_orchestrator.activities.execution import keep_the_queue_reason

    run = _run("running", FIRST)
    assert keep_the_queue_reason(run, ExecStatus(state="running")) is True
    assert run.queued_reason is None
    assert keep_the_queue_reason(run, ExecStatus(state="running")) is False


def test_a_long_message_is_cut() -> None:
    from tranibor_orchestrator.activities.execution import QUEUED_REASON_MAX, keep_the_queue_reason

    run = _run("queued", None)
    keep_the_queue_reason(run, ExecStatus(state="pending", message="x" * 5000))
    assert len(run.queued_reason) == QUEUED_REASON_MAX
