# SPDX-License-Identifier: Apache-2.0
"""`LentTurn`: one turn of a person's discussion, answered on the AI account they lent (S89-97, ADR 0307).

Started by the turn itself, one per turn (its id is `lent-turn-{conversation}-{n}`). One activity starts the
pod, waits for it or for the turn's end, and removes it; the pod answers the discussion itself, and the
activity closes a turn it left without a word. The payload names the turn, never the person's token nor a
text.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy

from .scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_core.lent_turn import LOST, WAIT

    from ..activities import lent_account as turn_activities

#: A worker lost while it waited: the next one finds the same pod by its name.
RETRY = RetryPolicy(initial_interval=timedelta(seconds=1), maximum_attempts=3)


@workflow.defn(name="LentTurn", sandboxed=False)
class LentTurn:
    @workflow.run
    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        names = ("conversation_id", "number", "project_id")
        return dict(
            await execute_on_its_queue(
                turn_activities.serve_lent_turn,
                {name: payload[name] for name in names},
                start_to_close_timeout=WAIT + timedelta(minutes=1),
                schedule_to_close_timeout=LOST,
                heartbeat_timeout=timedelta(seconds=60),
                retry_policy=RETRY,
            )
        )
