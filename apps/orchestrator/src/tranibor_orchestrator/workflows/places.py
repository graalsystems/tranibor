# SPDX-License-Identifier: Apache-2.0
"""A stage waits for a place under its organisation's limit of agents at work (ADR 0379).

`prepare_stage` answers `waiting` for a run beyond the limit, with nothing prepared. The workflow then asks
for a place (`ask_for_a_place`) and prepares the same run again once there is one: the same attempt, the
same run id. The wait is that activity's retries, which the Temporal server keeps: it takes no worker's slot
and adds nothing to the history, however long. It has no bound of its own: nothing is held meanwhile, no
key, no budget, no sandbox, and a wait that ended by itself would cost the work item an attempt for having
been patient. A person stops the run, or raises the limit; the alert on long queues says that it waits.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy

from .scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from ..activities import agent_places

#: The wait of a run for its organisation's place. Asked only for a preparation that answers `waiting`: no
#: history before this marker holds one.
WAITS_FOR_ITS_PLACE = "waits-for-its-organisation-s-place"

#: Without end: the activity says itself when the next try comes (`next_retry_delay`), and these seconds are
#: for a try that failed for another reason, the database away for a while included.
ASKS_UNTIL_THERE_IS_ONE = RetryPolicy(
    initial_interval=timedelta(seconds=15),
    backoff_coefficient=1.0,
    maximum_attempts=0,
)
#: The most `await_run` may take to read back a run that ended while it waited.
ENDED_ALREADY: dict[str, Any] = {"max_minutes": 1}


async def prepared_with_a_place(
    prepare: Callable[[], Awaitable[dict[str, Any]]],
    project_id: str,
    waits: Callable[[str], None] = lambda run_id: None,
) -> dict[str, Any]:
    """What `prepare` answers once its run has a place; `{"run_id", "ended": True}` when the run ended while
    it waited (a person stopped it), and `await_run` then reads how. `waits` is told the run that waits."""
    prepared = await prepare()
    while prepared.get("waiting") and workflow.patched(WAITS_FOR_ITS_PLACE):
        run_id = str(prepared["run_id"])
        waits(run_id)
        asked: dict[str, Any] = await execute_on_its_queue(
            agent_places.ask_for_a_place,
            {"project_id": project_id, "run_id": run_id},
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=ASKS_UNTIL_THERE_IS_ONE,
        )
        if asked.get("ended"):
            return {"run_id": run_id, "ended": True}
        prepared = await prepare()
    return prepared


__all__ = ["ASKS_UNTIL_THERE_IS_ONE", "ENDED_ALREADY", "WAITS_FOR_ITS_PLACE", "prepared_with_a_place"]
