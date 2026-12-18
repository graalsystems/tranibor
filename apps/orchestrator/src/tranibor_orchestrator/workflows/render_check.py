# SPDX-License-Identifier: Apache-2.0
"""`RenderCheck`: a revision a model wrote is opened before it is delivered (ADR 0309 §6, S97-04).

Started by the API when Ask writes a page or an Office layout, one per revision (its id is
`render-check-{id}`). One activity starts the pod, waits for it and removes it; the pod itself posts what the
revision showed, and the activity closes a check that said nothing. The payload names the revision, never its
content.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy

from .scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_core.render_check import LOST, WAIT

    from ..activities import render_check as check_activities

#: A worker lost while it waited: the next one finds the same pod by its name.
RETRY = RetryPolicy(initial_interval=timedelta(seconds=2), maximum_attempts=3)


@workflow.defn(name="RenderCheck", sandboxed=False)
class RenderCheck:
    @workflow.run
    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        return dict(
            await execute_on_its_queue(
                check_activities.check_render,
                {"check_id": payload["check_id"], "project_id": payload["project_id"]},
                start_to_close_timeout=WAIT + timedelta(minutes=1),
                schedule_to_close_timeout=LOST,
                heartbeat_timeout=timedelta(seconds=60),
                retry_policy=RETRY,
            )
        )
