"""What a run asked for itself does not outlive it (#3492).

A scope change left open after its run ended, or after its work item parked, was accepted when a person
decided it, and moved nothing. It is now closed as superseded when the run ends and when the work item
parks, and the request that says why the work item waits lists the paths asked for. A request of a run that
is still waiting stays open.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_contracts import StageResult, StageStatus
from tranibor_testkit.interpreter import scripted, start
from tranibor_testkit.interpreter import wait_state as _wait_state
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture
from .test_gateway_key_through_the_secret import _prepare_and_start

pytestmark = pytest.mark.asyncio


async def _file(setup: Fixture, kind: str, transition: str, run_id: str | None, path: str) -> str:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    payload: dict[str, Any] = {"paths": [path]} if kind == "scope_change" else {"kind": "host", "name": path}
    if run_id is not None:
        payload["run_id"] = run_id
    async with session_scope() as session:
        row = HumanRequest(
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id=transition,
            kind=kind,
            payload=payload,
            requested_at=utcnow(),
        )
        session.add(row)
        await session.flush()
        return row.id


async def _rows() -> dict[str, Any]:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = list((await session.execute(select(HumanRequest))).scalars())
        session.expunge_all()
        return {row.id: row for row in rows}


async def _rows_once_parked() -> list[Any]:
    """The rows once the parking is written: the interpreter answers its new state before the activity that
    mirrors it has run."""
    async with asyncio.timeout(30):
        while True:
            rows = list((await _rows()).values())
            asked = [row for row in rows if row.kind == "scope_change"]
            if asked and all(row.decided_at is not None for row in asked):
                return rows
            await asyncio.sleep(0.05)


async def _waiting_run(setup: Fixture) -> str:
    """Another run of the work item, on another step, still open."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        run = Run(
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            stage_role="verify",
            transition_id="t-verify",
            status="running",
        )
        session.add(run)
        await session.flush()
        return run.id


async def _end(setup: Fixture, run_id: str, how: str) -> None:
    from tranibor_orchestrator.activities.execution import cancel_run
    from tranibor_orchestrator.activities.interpretation import record_workflow_failure
    from tranibor_orchestrator.activities.outcome import record_run_outcome

    ids = {"project_id": setup.project_id, "run_id": run_id}
    if how == "cancelled":
        await cancel_run(ids)
    elif how == "interpreter died":
        await record_workflow_failure({**ids, "work_item_id": setup.work_item_id, "message": "gave up"})
    else:
        result = StageResult(status=StageStatus(how), summary=how)
        await record_run_outcome({**ids, "result": result.model_dump(mode="json", by_alias=True)})


@pytest.mark.parametrize("how", ["done", "failed", "needs_human", "cancelled", "interpreter died"])
async def test_a_run_that_ends_closes_what_it_asked_and_nothing_else(setup: Fixture, how: str) -> None:
    ended = await _prepare_and_start(setup)
    mine = [
        await _file(setup, "scope_change", "t-refine", ended, "README.md"),
        await _file(setup, "capability", "t-refine", ended, "*.example.com"),
    ]
    # An exact host outlives its run (TRANIBOR-48): a person still answers it.
    outlives = await _file(setup, "capability", "t-refine", ended, "example.com")
    other = await _waiting_run(setup)
    others = [
        await _file(setup, "scope_change", "t-verify", other, "docs/a.md"),
        await _file(setup, "capability", "t-verify", other, "example.org"),
    ]
    if how == "interpreter died":
        # The other run has its spend booked already: the failure ends only the one without.
        from tranibor_api.db.models import Run
        from tranibor_api.db.session import session_scope

        async with session_scope() as session:
            row = await session.get(Run, other)
            assert row is not None
            row.spend_collected = True

    await _end(setup, ended, how)
    rows = await _rows()
    assert all(rows[i].decided_at is not None for i in mine)
    assert all(rows[i].decision["approved"] is False for i in mine)
    assert all(rows[i].decided_at is None for i in others), "that run still waits for its answers"
    assert rows[outlives].decided_at is None, "an exact host stays open for a person"

    closed_at = [rows[i].decided_at for i in mine]
    await _end(setup, ended, how)
    assert [(await _rows())[i].decided_at for i in mine] == closed_at, "a replay changes nothing"


async def test_parking_leaves_the_request_of_a_run_still_waiting(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.tracker import mirror_state

    await use_workflow(setup)
    waiting = await _waiting_run(setup)
    kept = await _file(setup, "scope_change", "t-verify", waiting, "docs/a.md")
    filed_from_a_result = await _file(setup, "scope_change", "t-refine", None, "README.md")
    move = {"project_id": setup.project_id, "work_item_id": setup.work_item_id, "reason": "moved"}

    await mirror_state({**move, "state": "refining"})
    assert (await _rows())[filed_from_a_result].decided_at is None, "not parked: a person may grant it"

    await mirror_state({**move, "state": "needs_human"})
    rows = await _rows()
    assert rows[filed_from_a_result].decision["superseded"]
    assert rows[kept].decided_at is None


async def test_a_parked_stage_lists_what_it_asked_in_the_request_that_says_why(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    await use_workflow(setup)
    scripted(
        setup.adapters,
        StageResult(
            status=StageStatus.NEEDS_HUMAN,
            summary="the section lives outside the scope",
            reason="question",
            questions=[{"text": "Which currency?"}],
            scope_changes_requested=[{"paths": ["docs/billing.md"], "justification": "the section"}],
        ),
    )
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        rows = await _rows_once_parked()
        await handle.signal("control", {"action": "stop"})
        await handle.result()

    [asked] = [row for row in rows if row.kind == "scope_change"]
    assert asked.decision is not None and asked.decision["superseded"]
    [question] = [row for row in rows if row.kind == "question"]
    assert question.payload["question"] == (
        "Which currency?\n\nPaths asked for and not granted: docs/billing.md"
    )


async def test_the_abandon_step_of_a_failed_stage_lists_what_it_asked(setup: Fixture) -> None:
    """A step that failed until its attempts were spent parks without a request of its own: the abandon step
    says why, and what was asked."""
    from tranibor_orchestrator.activities.tracker import create_human_request, mirror_state

    await use_workflow(setup)
    run_id = await _prepare_and_start(setup)
    await _file(setup, "scope_change", "t-refine", run_id, "docs/billing.md")
    await _end(setup, run_id, "failed")
    await mirror_state(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "state": "needs_human",
            "reason": "invalid_result",
            "parked": ["needs_human", "refining", "t-refine"],
        }
    )

    created = await create_human_request(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "transition_id": "t-abandon",
            "kind": "approval",
            "payload": {"summary": "Approve the move to Abandoned?"},
        }
    )

    summary = (await _rows())[created["request_id"]].payload["parked"]["summary"]
    assert summary.endswith("Paths asked for and not granted: docs/billing.md"), summary
