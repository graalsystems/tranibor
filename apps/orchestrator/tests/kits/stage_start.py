"""Preparing and starting the stage of the fixture's work item, as the interpreter's activities do.

Shared by the tests of what refuses a run at its start: the executor and its isolation, and the data class
the run's model must answer to (S106-13).
"""

from __future__ import annotations

from typing import Any

from ..conftest import Fixture


async def _prepare(setup: Fixture) -> dict[str, Any]:
    from tranibor_orchestrator.activities import stage as activities

    return await activities.prepare_stage(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "transition_id": "t-implement",
            "role": "implement",
            "actor": "dev",
            "from_state": "ready",
            "to_state": "in_progress",
            "attempt": 1,
        }
    )


async def _start(setup: Fixture, plan: dict[str, Any]) -> dict[str, Any]:
    from tranibor_orchestrator.activities import stage as activities

    return await activities.start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "run_id": str(plan["run_id"]),
            "stage_input": plan["stage_input"],
        }
    )
