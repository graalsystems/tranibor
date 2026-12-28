# SPDX-License-Identifier: Apache-2.0
"""Migration, waits for external events and the mirror of the state.

Methods moved as they were from `workflows/interpreter.py`; the handlers stay on the class."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError, is_cancelled_exception

from ..activity_names import english_payload_keys
from ..scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_contracts import Workflow
    from tranibor_contracts.open_lists import STORED
    from tranibor_core import WorkflowEngine

    from ...activities import publications as publication_activities
    from ...activities import tracker as tracker_activities
    from ...activities.interpretation import (
        record_migration,
    )

from ..interpreter import (
    ESCALATION_CONTEXT_STORED,
    FAILED_STEP_HOLDS,
    MIGRATION_BY_DEFINITION,
    PUBLISH_OUTPUTS,
    STATUS_COMMENT_BEST_EFFORT,
    STATUS_COMMENT_MISS_PUBLISHED,
)
from .base import InterpreterBase
from .helpers import _MIGRATION, DEFAULT_RETRY, InterpreterInput


class ExternalMixin(InterpreterBase):
    """Migration, waits for external events and the mirror of the state."""

    async def _migrate_by_definition(
        self, params: InterpreterInput, engine: WorkflowEngine
    ) -> WorkflowEngine:
        """`migrate`: the target definition arrives in the signal, read and checked by the API.

        The ticket's pin follows it (a `continue_as_new` will reload it). A migration that became
        impossible (the state moved since the API's check) leaves the ticket alive, on its
        definition, and records it: `_migrate` used to kill it by raising inside the workflow.
        """
        requested, self.migration, self.workflow_override = self.migration, {}, None
        self.migrations += 1
        info = workflow.info()
        # S45-39: the keys are English for a run started after it, the recorded ones before.
        key_name, refusal_name = (
            ("key", "refusal") if english_payload_keys() else ("cle", "refus")
        )  # lang: fr-ok
        record = {
            "project_id": params.project_id,
            "work_item_id": params.work_item_id,
            key_name: f"{info.workflow_id}/{info.run_id}/{self.migrations}",
            "from_state": self.state,
        }
        try:
            target = Workflow.model_validate(requested.get("workflow") or {}, context={STORED: True})
            new_state = engine.can_migrate_to(target, self.state, dict(requested.get("state_mapping") or {}))
        except ValueError as refusal:  # a pydantic ValidationError is one
            await self._call(
                record_migration,
                {**record, refusal_name: str(refusal)[:2000]},
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=DEFAULT_RETRY,
            )
            return engine
        await self._call(
            record_migration,
            {
                **record,
                "to_state": new_state,
                "workflow_def_id": requested.get("workflow_def_id"),
                "workflow": f"{target.metadata.name}@{target.metadata.version}",
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=DEFAULT_RETRY,
        )
        self.state, self.entered_by = new_state, None
        await self._mirror(params, f"migrated to {target.metadata.name}@{target.metadata.version}")
        return WorkflowEngine(target)

    def _migrate(self, engine: WorkflowEngine) -> WorkflowEngine:
        """Old path, kept to replay the histories from before `MIGRATION_BY_DEFINITION`."""
        override = self.workflow_override or {}
        self.workflow_override, self.migration = None, {}
        definition = override.get("workflow") or override.get("json") or override
        target = Workflow.model_validate(definition, context={STORED: True})
        new_engine = WorkflowEngine(target)
        self.state = WorkflowEngine(engine.wf).can_migrate_to(target, self.state, self.state_mapping)
        self.entered_by = None
        return new_engine

    async def _wait_external(self, engine: WorkflowEngine, context: dict[str, Any]) -> str | None:
        """A waiting state with no outgoing transition: the human board decides.

        A requested migration wakes it too (`_MIGRATION`): a parked ticket has no other decision
        point, and would otherwise wait for an event that may never come. A history from before
        `MIGRATION_BY_DEFINITION` was not woken: it replays waiting for the next event, as then.
        """
        while not self.stopped:
            awaiting = self.awaited is not None
            left = self._awaited_wait(self._suspension_left())
            try:
                await workflow.wait_condition(self._external_wakes, timeout=left)
            except TimeoutError:
                if awaiting:
                    await self._awaited_timed_out()
                    continue
                # `sandbox.suspend_max_hours` passed without an answer: the sandbox goes, and
                # the answer, when it comes, replays the stage.
                await self._release_suspension()
                continue
            if await self._replay_requested():
                return (
                    await self._resume("replay requested", self.pending_request, engine=engine)
                ).next_state
            if self.migration and not (self.inbox or self.decisions or self.stopped):
                if workflow.patched(MIGRATION_BY_DEFINITION):
                    return _MIGRATION
                await workflow.wait_condition(
                    lambda: bool(self.inbox) or bool(self.decisions) or self.stopped
                )
            if (moved := self._moved_on_the_tracker(engine)) is not None:
                return moved
            while (decision := self._take_decision()) is not None:
                if self._answer_resumes(decision):
                    if self.suspension is not None:
                        self.suspension["answered"] = True
                    resumed = await self._resume(
                        "answered", decision.get("request_id"), decision, engine=engine
                    )
                    return resumed.next_state
                if decision.get("approved"):
                    transitions = engine.wf.transitions_from(self.state)
                    if transitions:
                        return transitions[0].to
            if (answered := await self._answer_awaited(engine)) is not None:
                return answered.next_state
        return None

    def _moved_on_the_tracker(self, engine: WorkflowEngine) -> str | None:
        """The inbox read: the state a person moved the ticket to on the tracker, if one did; every other
        event absorbed."""
        while self.inbox:
            event = self.inbox.popleft()
            if event.get("type") == "tracker.item.moved":
                to_status = event.get("payload", {}).get("to_status")
                for name, state in engine.wf.states.items():
                    if state.tracker and state.tracker.status == to_status:
                        return name
            self._absorb(event)
        return None

    def _external_wakes(self) -> bool:
        """What wakes a waiting state: an event, a decision, a stop, a migration, a replay to play, or
        the actions a parked step waits for, all settled."""
        return (
            bool(self.inbox)
            or bool(self.decisions)
            or self.stopped
            or bool(self.migration)
            or self._rerun_playable()
            or self._awaited_settled()
        )

    async def _hold_where_it_started(
        self, params: InterpreterInput, kind: str, transition: Any, decision: Any
    ) -> None:
        """A failed step escalated back to the state it started from (`FAILED_STEP_HOLDS`, tranibor#2808):
        selecting it again would replay the same failure at once. The work item holds there, paused, until a
        person resumes or stops it, and a work item that names a task leaves its person a note in their
        inbox (`note_held_step`), with the reason and what the work item has cost. A step already held
        (a person's stop, a subscription's) is left as it is."""
        # The condition first, `patched` next: a history without such an escalation never asks.
        if not (
            kind in ("agent", "job", "decision")
            and decision.escalated
            and decision.next_state == transition.from_
            and not self.paused
            and workflow.patched(FAILED_STEP_HOLDS)
        ):
            return
        reason = str(decision.reason or "")
        self.paused = True
        await self._call(
            tracker_activities.note_held_step,
            {
                "project_id": params.project_id,
                "work_item_id": params.work_item_id,
                "transition": transition.key,
                "reason": reason[:500],
                "run_id": self.last_run,
                "cost_usd": round(self.cost_usd, 4),
            },
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=DEFAULT_RETRY,
        )

    async def _mirror(self, params: InterpreterInput, reason: str) -> None:
        mirrored: dict[str, Any] = {
            "project_id": params.project_id,
            "work_item_id": params.work_item_id,
            "state": self.state,
            "reason": reason,
        }
        if (
            self.resume_point is not None
            and self._is_parked()
            and workflow.patched(ESCALATION_CONTEXT_STORED)
        ):
            mirrored["parked"] = list(self.resume_point)  # where it resumes, for a restarted interpreter
        await self._call(
            tracker_activities.mirror_state,
            mirrored,
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=DEFAULT_RETRY,
        )
        # `mirror_state` stays blocking: it writes the work item's state in the same transaction as
        # the board, and a state the platform did not record is not one to go on from.
        try:
            await execute_on_its_queue(
                tracker_activities.update_status_comment,
                {"project_id": params.project_id, "work_item_id": params.work_item_id},
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=DEFAULT_RETRY,
            )
        except ActivityError as error:
            if is_cancelled_exception(error) or not workflow.patched(STATUS_COMMENT_BEST_EFFORT):
                raise
            # Only a mirror of what the platform holds: the next `_mirror` rewrites it whole.
            workflow.logger.warning(
                "status comment not updated, the work item goes on",
                extra={
                    "project": params.project_slug,
                    "work_item": params.work_item_id,
                    "state": self.state,
                    "error": str(error.cause or error),
                },
            )
            if workflow.patched(STATUS_COMMENT_MISS_PUBLISHED):
                await execute_on_its_queue(
                    tracker_activities.record_status_comment_missed,
                    {
                        "project_id": params.project_id,
                        "work_item_id": params.work_item_id,
                        "state": self.state,
                        "error": str(error.cause or error),
                    },
                    start_to_close_timeout=timedelta(minutes=1),
                    retry_policy=DEFAULT_RETRY,
                )

    async def _publish_outputs(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, decision: Any
    ) -> None:
        """Publish what the accepted step's transition declares, one activity an output (S95-12).

        Never the step's failure: what the platform refuses the activity tells on the ticket, and one that
        does not succeed once its retries are spent is told there too, and the work item goes on."""
        # The condition first, `patched` next: a transition that publishes nothing asks nothing.
        if not (transition.publish and decision.accepted and workflow.patched(PUBLISH_OUTPUTS)):
            return
        for name, publication in transition.publish.items():
            published: dict[str, Any] = {
                "project_id": params.project_id,
                "work_item_id": params.work_item_id,
                "run_id": self.last_run,
                "workflow": engine.wf.metadata.name,
                "workflow_version": engine.wf.metadata.version,
                "transition": transition.key,
                "name": name,
                # The version that was accepted, recorded with the run or with the person's decision: never
                # read here, or what was written since would be published.
                "version": self.accepted_versions.get(name),
                "publication": publication.model_dump(mode="json"),
                # This acceptance: the same at every attempt, and when the workflow replays.
                "key": str(workflow.uuid4()),
            }
            try:
                await execute_on_its_queue(
                    publication_activities.publish_step_output,
                    published,
                    start_to_close_timeout=timedelta(minutes=2),
                    retry_policy=DEFAULT_RETRY,
                )
            except ActivityError as error:
                if is_cancelled_exception(error):
                    raise
                said = str(error.cause or error)
                workflow.logger.warning(
                    "output not published, the work item goes on",
                    extra={"project": params.project_slug, "work_item": params.work_item_id, "error": said},
                )
                await execute_on_its_queue(
                    publication_activities.record_output_not_published,
                    {**published, "error": said},
                    start_to_close_timeout=timedelta(minutes=1),
                    retry_policy=DEFAULT_RETRY,
                )
