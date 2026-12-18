# SPDX-License-Identifier: Apache-2.0
"""What a transition's `when` reads (ADR 0331): the last stage's answer, then the work item's values."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow

from ..scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_core import WorkflowEngine
    from tranibor_core.dsl.when_values import when_values

    from ...activities.interpretation import work_item_values

from ..interpreter import WHEN_READS_THE_WORK_ITEM
from .base import InterpreterBase
from .helpers import DEFAULT_RETRY, InterpreterInput


class WhenValuesMixin(InterpreterBase):
    async def _when_values(self, params: InterpreterInput, engine: WorkflowEngine) -> dict[str, Any] | None:
        """What the `when` of the transitions leaving the state read (ADR 0331): the last stage's answer, and
        under it the work item's values of the names that answer does not hold. The condition first,
        `patched` next: a state whose `when` read only the last stage's answer asks nothing, and selects
        exactly as before (ADR 0106)."""
        needed = engine.item_values_needed(self.state, self.last_stage, self.last_outputs)
        if not needed or not workflow.patched(WHEN_READS_THE_WORK_ITEM):
            return self.last_outputs
        read = await execute_on_its_queue(
            work_item_values,
            {"project_id": params.project_id, "work_item_id": params.work_item_id, "names": needed},
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=DEFAULT_RETRY,
        )
        return when_values(self.last_outputs, read)
