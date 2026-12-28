# SPDX-License-Identifier: Apache-2.0
"""The interpreter waits for an unreachable service instead of dying.

An activity retries a few times over some thirty seconds (`DEFAULT_RETRY`). When what failed is an
outage (`tranibor_orchestrator.outage`) or a Temporal timeout, the interpreter keeps the work item alive,
says it waits, and asks the same activity again with a growing delay for `WINDOW`. The activities are
replayable (ADR 0008), so asking again has no double effect. Past the window it fails as before, with a
message that names the service. A pause holds the next try; a stop ends the wait.
"""

from __future__ import annotations

import contextlib
from datetime import datetime, timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, TimeoutError, TimeoutType

from ..scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from ...activities.interpretation import message_of, record_platform_wait
    from ...outage import SOMETHING, UNREACHABLE

from .base import InterpreterBase
from .helpers import DEFAULT_RETRY, POLL_RETRY, wait_signal

#: The marker of the wait. Asked only when an activity failed on an outage: no history recorded before
#: holds it, and a replayed one fails as it did.
OUTAGE_WAITS = "infrastructure-outage-waits"
#: How long one activity waits for its service before the work item fails.
WINDOW = timedelta(hours=6)
FIRST_DELAY = timedelta(seconds=30)
LONGEST_DELAY = timedelta(minutes=5)
#: How long a wait scheduled on its own queue (ADR 0371) stays without a worker: longer than a restart of
#: every `executor` worker, and what a rollback to a release that does not serve that queue costs a run.
FOLLOWED_WITHIN = timedelta(minutes=10)
#: The failure's type once the window is over.
OUTAGE_OVER = "PlatformOutage"


class StopWhileWaitingError(Exception):
    """A person stopped the work item while it waited for a service: the interpreter closes it."""


def unreachable_in(error: ActivityError) -> str | None:
    """The service an activity's failure says it could not reach, or `None` for any other failure."""
    cause = error.cause
    if isinstance(cause, TimeoutError):
        return SOMETHING  # no answer within the activity's own bound
    if isinstance(cause, ApplicationError) and not cause.non_retryable:
        for detail in cause.details:
            if isinstance(detail, dict) and UNREACHABLE in detail:
                return str(detail[UNREACHABLE])
    return None


def _nobody_took_it(error: ActivityError) -> bool:
    return isinstance(error.cause, TimeoutError) and error.cause.type is TimeoutType.SCHEDULE_TO_START


class OutageMixin(InterpreterBase):
    """`_call`: an activity of the interpreter, asked again while its service is unreachable."""

    async def _call(
        self,
        activity: Any,
        arg: Any,
        *,
        retry_policy: RetryPolicy,
        stoppable: bool = True,
        **options: Any,
    ) -> Any:
        since: datetime | None = None
        delay = FIRST_DELAY
        said = False
        while True:
            try:
                answer = await execute_on_its_queue(activity, arg, retry_policy=retry_policy, **options)
                break
            except ActivityError as error:
                service = unreachable_in(error)
                if _nobody_took_it(error):
                    # Its queue has no worker, or none free: the activity's declared queue has.
                    options.pop("schedule_to_start_timeout", None)
                    options.pop("task_queue", None)
                waits = retry_policy in (DEFAULT_RETRY, POLL_RETRY)
                if service is None or not waits or not workflow.patched(OUTAGE_WAITS):
                    raise
                since = since or workflow.now()
                if workflow.now() - since >= WINDOW:
                    hours = int(WINDOW.total_seconds() // 3600)
                    raise ApplicationError(
                        f"{service} stayed unreachable for {hours} hours ({message_of(error)}): start the "
                        "work item again once it answers",
                        type=OUTAGE_OVER,
                        non_retryable=True,
                    ) from error
                if not said:
                    said = True
                    self.waiting_on = service
                    self.outage_waits += 1
                # Written again at each try: the first write fails when the database is what is down.
                await self._say_the_wait(
                    {
                        "service": service,
                        "activity": error.activity_type,
                        "since": since.isoformat(),
                        "until": (since + WINDOW).isoformat(),
                    }
                )
                await wait_signal(lambda: stoppable and self.stopped, delay)
                await workflow.wait_condition(lambda: not self.paused or self.stopped)
                if stoppable and self.stopped:
                    await self._wait_is_over()
                    raise StopWhileWaitingError from error
                delay = min(delay * 2, LONGEST_DELAY)
        if said:
            await self._wait_is_over()
        return answer

    async def _wait_is_over(self) -> None:
        self.outage_waits -= 1
        if self.outage_waits == 0:  # steps of a `parallel:` group may wait together
            self.waiting_on = None
            await self._say_the_wait(None)

    async def _say_the_wait(self, wait: dict[str, Any] | None) -> None:
        """Best effort: what a screen shows must never decide whether the work item goes on."""
        with contextlib.suppress(ActivityError):
            await execute_on_its_queue(
                record_platform_wait,
                {
                    "project_id": self.project_id,
                    "work_item_id": self.work_item_id,
                    "state": self.state,
                    "wait": wait,
                },
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=2, initial_interval=timedelta(seconds=1)),
            )
