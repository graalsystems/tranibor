"""S101-01 (ADR 0326): the orchestrator records when a run was admitted and when its outcome was settled.

On 2026-12-17 a run's `started_at` was its creation, before the executor admitted it (`max_active`): its
duration mixed a wait for one of three slots with its work. `admitted_at` comes from the executor (its claim,
its Job's start), or is `queued_at` for an executor without a queue; `settled_at` is written when the work
item moves on from the run (its state changed, the next attempt replaced it, or the interpreter's failure was
recorded).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from tranibor_contracts import ExecutorKind
from tranibor_core.domain import ExecRef, ExecStatus, StageJobSpec, aware

from .conftest import Fixture
from .test_gateway_key_through_the_secret import _plan, _run

pytestmark = pytest.mark.asyncio

#: When the executor says it made the run's claim.
CLAIMED = datetime(2026, 12, 17, 10, 12, tzinfo=UTC)


class _QueueingExecutor:
    """Queues, then admits and says when, as `agent_sandbox` does with its claim's creation."""

    kind = ExecutorKind.AGENT_SANDBOX
    capabilities = frozenset({"queue"})

    def __init__(self) -> None:
        self.admitted = False

    async def start(self, spec: StageJobSpec) -> ExecRef:
        return ExecRef(
            kind=self.kind, name=f"run-{spec.run_id}", namespace=spec.namespace, run_id=spec.run_id
        )

    async def status(self, ref: ExecRef) -> ExecStatus:
        if self.admitted:
            return ExecStatus(state="running", admitted_at=CLAIMED)
        return ExecStatus(state="pending", message="waiting for a slot: 3 of 3 taken")

    async def cancel(self, ref: ExecRef) -> None:
        return None

    def logs(self, ref: ExecRef) -> Any:
        raise NotImplementedError


async def _prepare_and_start(setup: Fixture, attempt: int = 1) -> str:
    from tranibor_orchestrator.activities import stage as activities

    prepared = await activities.prepare_stage(_plan(setup, attempt))
    await activities.start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "stage_input": prepared["stage_input"],
        }
    )
    return str(prepared["run_id"])


async def _end(run_id: str, status: str = "failed") -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        run.status, run.ended_at = status, utcnow()


async def test_a_queued_run_is_admitted_when_its_executor_says_not_when_it_was_created(
    setup: Fixture,
) -> None:
    from tranibor_orchestrator.activities import stage as activities

    executor = _QueueingExecutor()
    setup.adapters.executor = executor
    run_id = await _prepare_and_start(setup)
    queued = await _run(run_id)
    assert queued.status == "queued" and queued.admitted_at is None, "waiting for a slot is no admission"

    executor.admitted = True
    await activities.await_run(
        {"project_id": setup.project_id, "run_id": run_id, "timeout_minutes": 0, "poll_seconds": 0.01}
    )
    admitted = await _run(run_id)
    assert aware(admitted.admitted_at) == CLAIMED, "the executor's own instant"
    assert admitted.started_at is not None and admitted.queued_at == admitted.started_at


async def test_an_executor_without_a_queue_admits_the_run_as_it_is_queued(setup: Fixture) -> None:
    run_id = await _prepare_and_start(setup)
    run = await _run(run_id)
    assert run.admitted_at is not None and run.admitted_at == run.started_at


async def test_the_next_attempt_settles_the_run_it_replaces(setup: Fixture) -> None:
    first = await _prepare_and_start(setup, attempt=1)
    await _end(first)
    assert (await _run(first)).settled_at is None, "over, but its outcome not applied yet"

    second = await _prepare_and_start(setup, attempt=2)

    settled = await _run(first)
    assert settled.settled_at is not None and aware(settled.settled_at) >= aware(settled.ended_at)
    assert (await _run(second)).settled_at is None


async def test_a_state_change_settles_the_runs_that_are_over_once(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_orchestrator.activities import tracker as module

    class _Tracker:
        async def set_state(self, key: str, mapping: Any) -> None:
            return None

    monkeypatch.setattr(module, "tracker_for", lambda *_: _Tracker())
    run_id = await _prepare_and_start(setup)
    await _end(run_id, "succeeded")
    payload = {"project_id": setup.project_id, "work_item_id": setup.work_item_id, "reason": "decided"}

    await module.mirror_state({**payload, "state": "awaiting_spec_approval"})
    settled = (await _run(run_id)).settled_at
    await module.mirror_state({**payload, "state": "inbox"})

    assert settled is not None and (await _run(run_id)).settled_at == settled, "written once"


async def test_the_interpreter_s_failure_settles_its_runs(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.interpretation import record_workflow_failure

    run_id = await _prepare_and_start(setup)
    await _end(run_id)
    await record_workflow_failure(
        {"project_id": setup.project_id, "work_item_id": setup.work_item_id, "message": "died"}
    )
    assert (await _run(run_id)).settled_at is not None
