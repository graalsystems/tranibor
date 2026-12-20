# SPDX-License-Identifier: Apache-2.0
"""A transition a release train carried (`via: release_train`), read back in a stored workflow version.

The release train was removed by ADR 0302 (S58-30c): no version can be published with one, but a work item
keeps the version it started with. **One that reaches the step now goes to a person**, with the reason; one
that waited for its train when the platform was upgraded leaves it the time of a last departure, then does
the same. What follows the marker's old answer is the boarding and the wait every recorded history carries:
it replays, and no worker registers the activity it names any more."""

from __future__ import annotations

from datetime import timedelta
from functools import partial
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError

from ..scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_core import Decision, WorkflowEngine

from ..interpreter import RELEASE_TRAIN_REMOVED, TRAIN_PER_ENVIRONMENT
from .base import InterpreterBase
from .helpers import DEFAULT_RETRY, InterpreterInput, _for_this_environment, wait_signal

#: The boarding's activity, by the name the histories carry. Nothing registers it (ADR 0302).
BOARDING = "signal_train"
#: How long a work item that was waiting at the upgrade leaves its train, which finished a departure under
#: way and took no other: its promotion, soak and verification. A 0.33 worker ended the trains when it
#: started; their code was deleted by S58-30d.
LAST_DEPARTURE = timedelta(hours=2)
REACHED = "the release train was removed and cannot take this work item"
WAITED = "the release train was removed and did not announce the end of this work item's deployment"


class TrainsMixin(InterpreterBase):
    """A transition a release train carried."""

    async def _run_train(self, params: InterpreterInput, engine: WorkflowEngine, transition: Any) -> Any:
        """The step of a work item whose workflow still names a train: a person's now."""
        self.train_visits += 1
        visit = self.train_visits
        if workflow.patched(f"{RELEASE_TRAIN_REMOVED}-visit-{visit}"):
            return await self._train_is_gone(params, engine, transition, REACHED)
        env = transition.train.env if transition.train else "prod"
        per_environment = workflow.patched(TRAIN_PER_ENVIRONMENT)
        boarding: dict[str, Any] = {
            "project_id": params.project_id,
            "project_slug": params.project_slug,
            "work_item_id": params.work_item_id,
            "env": env,
        }
        try:
            await execute_on_its_queue(
                BOARDING,
                boarding,
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=DEFAULT_RETRY,
            )
        except ActivityError:
            # Boarding when the workers changed: the new ones carry no such activity. A history that failed
            # here before the marker keeps its end.
            if not workflow.patched(f"{RELEASE_TRAIN_REMOVED}-boarding-{visit}"):
                raise
            return await self._train_is_gone(params, engine, transition, REACHED)
        return await self._wait_for_the_last_departure(params, engine, transition, env, per_environment)

    async def _wait_for_the_last_departure(
        self,
        params: InterpreterInput,
        engine: WorkflowEngine,
        transition: Any,
        env: str,
        per_environment: bool,
    ) -> Any:
        """The wait for the train a work item had boarded: it warns the work item when it ends (ADR 0041).
        Past the upgrade, at most `LAST_DEPARTURE`, and a requested migration ends it."""
        timeout = timedelta(hours=transition.timeout_hours or 72)
        waited = timedelta()
        step = timedelta(minutes=10)
        last = False
        while waited < timeout and not self.stopped:
            self.train_waits += 1
            if not last and workflow.patched(f"{RELEASE_TRAIN_REMOVED}-wait-{self.train_waits}"):
                last = True
                timeout = min(timeout, waited + LAST_DEPARTURE)
            await wait_signal(partial(self._woken, last), step)
            while self.inbox:
                event = self.inbox.popleft()
                if per_environment and not _for_this_environment(event, env):
                    # A finished staging is not prod: a ticket that takes two trains in a row
                    # used to take the second as delivered as soon as the first was.
                    self._absorb(event)
                    continue
                if event.get("type") in {"cd.rollout.completed", "cd.app.synced"}:
                    return engine.after_carrier(transition, ok=True)
                if event.get("type") in {"cd.rollout.aborted", "cd.app.degraded"}:
                    return engine.after_carrier(transition, ok=False)
                self._absorb(event)
            if last and self.migration:
                return None  # the main loop migrates the work item
            waited += step
        if last and not self.stopped:
            return await self._train_is_gone(params, engine, transition, WAITED)
        return engine.after_carrier(transition, ok=False)

    def _woken(self, last: bool) -> bool:
        """What ends ten minutes of waiting early: an event, a stop and, past the upgrade, a migration."""
        return bool(self.inbox) or self.stopped or (last and bool(self.migration))

    async def _train_is_gone(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, why: str
    ) -> Decision:
        """The step goes to a person: it parks in the workflow's question state, with a request; a workflow
        that declares none holds where it is, paused, until a person migrates, resumes or stops it.
        Selecting the step again would only come back here."""
        target = engine.question_state() or transition.from_
        if target == transition.from_:
            self.paused = True
        else:
            await self._create_request(
                params,
                transition,
                kind="approval",
                payload={
                    "question": f"{why[0].upper()}{why[1:]} ({transition.from_} -> {transition.to}). Migrate "
                    "the work item to a version of its workflow that deploys without a train, move it on, or "
                    "stop it.",
                    "options": [],
                    "summary": why,
                },
            )
        return Decision(target, escalated=True, reason=f"{why}: a person decides what follows")
