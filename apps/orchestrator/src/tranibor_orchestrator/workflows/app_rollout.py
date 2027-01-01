# SPDX-License-Identifier: Apache-2.0
"""`AppRollout`: an app's customers moved to a version, a few first (S112-43, ADR 0393).

It keeps no state of its own: the rows of the rollout say what is done and what is next, so a restarted
worker, or a run started again, goes on where they are. `wake` says that a person continued or stopped it."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy

from .scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from ..activities import app_rollout as app_rollout_activities

#: No end to the attempts: what a customer refuses is recorded by the activity, what is raised passes.
RETRY = RetryPolicy(initial_interval=timedelta(seconds=5), maximum_interval=timedelta(minutes=5))
#: A pass that waits reads its rows again this often, so that a lost `wake` costs no more.
AGAIN = timedelta(hours=1)


@workflow.defn(name="AppRollout", sandboxed=False)
class AppRollout:
    def __init__(self) -> None:
        self.woken = False

    @workflow.signal
    def wake(self, _: Any = None) -> None:
        self.woken = True

    @workflow.run
    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        while True:
            self.woken = False
            state = await execute_on_its_queue(
                app_rollout_activities.plan_app_rollout_wave,
                payload,
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=RETRY,
            )
            if state["status"] in ("done", "stopped"):
                return {"status": state["status"]}
            if state["status"] == "waiting":
                with contextlib.suppress(TimeoutError):
                    await workflow.wait_condition(lambda: self.woken, timeout=AGAIN)
            else:
                await asyncio.gather(
                    *(
                        execute_on_its_queue(
                            app_rollout_activities.move_app_customer,
                            {**payload, "step_id": step_id},
                            start_to_close_timeout=timedelta(minutes=10),
                            retry_policy=RETRY,
                        )
                        for step_id in state["steps"]
                    )
                )
            if workflow.info().is_continue_as_new_suggested():
                workflow.continue_as_new(payload)
