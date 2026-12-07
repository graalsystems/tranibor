"""The gate activity tells the gates where the run executed (S89-51): the run's row, not the agent's word."""

from __future__ import annotations

from typing import Any

import pytest

pytestmark = pytest.mark.asyncio

RESULT = {
    "schema": "tranibor/StageResult/v1",
    "status": "done",
    "summary": "ok",
    "evidence": {"facts": {"tests_passed": 12}, "measured": ["facts.tests_passed"]},
}


async def _gate_on(setup: Any, number: int, executed_at: str | None) -> dict[str, Any]:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.gates import evaluate_gates

    async with session_scope(orgs="*") as session:
        run = Run(
            id=f"northwind-billing-api-{number}-t-sourcing-1",
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id="t-sourcing",
            stage_role="sourcing",
            attempt=1,
            actor="agent",
            status="succeeded",
            stage_input={},
            result=RESULT,
            executed_at=executed_at,
        )
        session.add(run)
    params = {"keys": ["tests_passed"], "measured_only": True}
    [outcome] = await evaluate_gates(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "run_id": run.id,
            "gates": [{"name": "evidence_facts", "params": params}],
        }
    )
    return outcome


async def test_a_run_placed_on_a_persons_runner_declares_its_facts(setup: Any) -> None:
    refused = await _gate_on(setup, 201, "outpost:op_1")
    assert refused["passed"] is False and "declared, not measured: tests_passed" in refused["detail"]


async def test_a_run_of_the_platform_keeps_what_its_runner_measured(setup: Any) -> None:
    assert (await _gate_on(setup, 202, "platform"))["passed"] is True
