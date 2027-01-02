# SPDX-License-Identifier: Apache-2.0
"""`TrackerReconciliation`: the tracker's fallback polling (docs/plan/03, S3-06).

Webhooks are the nominal path. They get lost: failed delivery, unreachable platform, secret
rotated during maintenance. This workflow periodically rereads the tracker's candidates and
catches up on what is missing. It is a net, not a scheduler: it decides nothing, it hands control
back to `WorkflowInterpreter`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

from .scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from ..activities import mailbox as mailbox_activities
    from ..activities import schedules as schedule_activities
    from ..activities import tracker as tracker_activities

RETRY = RetryPolicy(maximum_attempts=3, initial_interval=timedelta(seconds=5))

# Beyond this, the history grows for nothing: we restart clean with `continue_as_new`.
PASSES_BEFORE_CONTINUE = 200

#: A member's space's loop ends after this many idle passes in a row (S105-19, #3843): two, because the
#: first pass of a loop started on a work item's birth may run before that birth is committed.
IDLE_PASSES_BEFORE_END = 2
#: The patch of that end: a history recorded before it never ended on idle passes.
IDLE_END_PATCH = "space-loop-ends-when-idle"
#: The patch of the mail pass (S112-63): a history recorded before it never read a mailbox.
MAIL_PATCH = "poll-mailboxes"


@dataclass
class ReconciliationInput:
    project_slug: str
    #: The project's organisation (#3222). A running loop has none: it resolves its slug alone, as before.
    project_org_id: str = ""
    interval_seconds: int = 60
    passes: int = 0
    max_passes: int = PASSES_BEFORE_CONTINUE


@workflow.defn(name="TrackerReconciliation", sandboxed=False)
class TrackerReconciliation:
    def __init__(self) -> None:
        self.passes = 0
        self.last: dict[str, Any] = {}
        self.fired: dict[str, Any] = {}
        self.stopped = False
        self.wake = False
        #: Idle passes in a row (`reconcile_tracker` says `idle`), since the last `reconcile_now`.
        self.idle_passes = 0
        self.mail: dict[str, Any] = {}
        #: Whether this run's loop has taken its place in the minute, for its mail.
        self.spread = False

    @workflow.query
    def status(self) -> dict[str, Any]:
        return {
            "passes": self.passes,
            "last": self.last,
            "fired": self.fired,
            "stopped": self.stopped,
            "mail": self.mail,
        }

    @workflow.signal
    def stop(self, payload: dict[str, Any] | None = None) -> None:
        """Clean stop: an archived project no longer has to poll its tracker."""
        self.stopped = True

    @workflow.signal
    def reconcile_now(self, payload: dict[str, Any] | None = None) -> None:
        """Immediate catch-up, without waiting for the interval to end. Something new may have come (a work
        item born in a space): the idle passes counted so far no longer say the loop may end."""
        self.wake = True
        self.idle_passes = 0

    @workflow.run
    async def run(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        params = ReconciliationInput(**payload)
        done = 0
        while not self.stopped and done < params.max_passes:
            # A pass that fails (tracker unreachable, GitHub App not yet installed) does not kill the
            # loop: it says so in its status and runs again at the next interval. On the dev tenant,
            # on 8 October, three failures without the App had left `reconcile-dev` dead for good, and
            # the `agent-ready` issues were never read again (S22-06).
            # The project's schedules open their work items first, so that this same pass starts
            # them (S38-11). Patched: a history recorded before it replays without the call.
            if workflow.patched("fire-schedules"):
                try:
                    self.fired = await execute_on_its_queue(
                        schedule_activities.fire_schedules,
                        _project_payload(params),
                        start_to_close_timeout=timedelta(minutes=2),
                        retry_policy=RETRY,
                    )
                except ActivityError as erreur:
                    self.fired = {"error": str(erreur.cause or erreur)}
            try:
                self.last = await execute_on_its_queue(
                    tracker_activities.reconcile_tracker,
                    _project_payload(params),
                    start_to_close_timeout=timedelta(minutes=5),
                    retry_policy=RETRY,
                )
            except ActivityError as erreur:
                self.last = {"error": str(erreur.cause or erreur)}
            # A project with a mailbox reads it after its tracker (S112-63). Patched: a history recorded
            # before it replays without the call.
            if self.last.get("mail") and workflow.patched(MAIL_PATCH):
                await self._read_mail(params)
            done += 1
            self.passes = params.passes + done
            self.wake = False
            # A member's space with nothing to catch up ends its loop (S105-19): two idle passes in a row,
            # with no `reconcile_now` between them. A work item born in it starts the loop again. Patched: a
            # history recorded before it, whose passes never said `idle`, replays without the end.
            self.idle_passes = self.idle_passes + 1 if self.last.get("idle") is True else 0
            if self.idle_passes >= IDLE_PASSES_BEFORE_END and workflow.patched(IDLE_END_PATCH):
                self.stopped = True
                return {"passes": self.passes, "stopped": True, "idle": True}
            await _wait(lambda: self.stopped or self.wake, timedelta(seconds=max(1, params.interval_seconds)))
        if self.stopped:
            return {"passes": self.passes, "stopped": True}
        workflow.continue_as_new(
            {
                "project_slug": params.project_slug,
                **({"project_org_id": params.project_org_id} if params.project_org_id else {}),
                "interval_seconds": params.interval_seconds,
                "passes": self.passes,
                "max_passes": params.max_passes,
            }
        )
        return None

    async def _read_mail(self, params: ReconciliationInput) -> None:
        if not self.spread:
            # Loops started together would wake every mailbox server in the same second: each moves, once,
            # to its own place in the interval, by its project.
            self.spread = True
            seconds = _place(params, max(1, params.interval_seconds))
            await _wait(lambda: self.stopped, timedelta(seconds=seconds))
        try:
            self.mail = await execute_on_its_queue(
                mailbox_activities.poll_mailboxes,
                _project_payload(params),
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=RETRY,
            )
        except ActivityError as erreur:
            self.mail = {"error": str(erreur.cause or erreur)}


def _place(params: ReconciliationInput, interval: int) -> int:
    """This project's second within the interval."""
    digest = hashlib.sha256(f"{params.project_org_id}/{params.project_slug}".encode()).digest()
    return int.from_bytes(digest[:4], "big") % interval


def _project_payload(params: ReconciliationInput) -> dict[str, Any]:
    """What an activity loads the project by: the slug, and its organisation when the loop knows it.
    Not a command change: the activity is the same, only its input has one more key."""
    return {
        "project_slug": params.project_slug,
        **({"project_org_id": params.project_org_id} if params.project_org_id else {}),
    }


async def _wait(condition: Any, timeout: timedelta) -> bool:  # noqa: ASYNC109
    """A `wait_condition` that returns `False` on expiry rather than raising."""
    try:
        await workflow.wait_condition(condition, timeout=timeout)
    except TimeoutError:
        return False
    return True
