# SPDX-License-Identifier: Apache-2.0
"""`AccountCheck`: whether an AI account a person lent still answers (S89-96, ADR 0306).

Started by its person, one per check (its id is `account-check-{id}`). One activity starts the pod, waits for
it and removes it; the pod itself says how the account answered, and the activity closes a check that said
nothing. The payload names the check, never the person's token.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy

from .scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_core.account_check import LOST, WAIT

    from ..activities import account_check as check_activities

#: A worker lost while it waited: the next one finds the same pod by its name.
RETRY = RetryPolicy(initial_interval=timedelta(seconds=2), maximum_attempts=3)


@workflow.defn(name="AccountCheck", sandboxed=False)
class AccountCheck:
    @workflow.run
    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        return dict(
            await execute_on_its_queue(
                check_activities.check_account,
                {"check_id": payload["check_id"], "project_id": payload["project_id"]},
                start_to_close_timeout=WAIT + timedelta(minutes=1),
                schedule_to_close_timeout=LOST,
                heartbeat_timeout=timedelta(seconds=60),
                retry_policy=RETRY,
            )
        )
