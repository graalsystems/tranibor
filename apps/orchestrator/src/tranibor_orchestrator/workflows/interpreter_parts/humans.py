# SPDX-License-Identifier: Apache-2.0
"""A transition a person decides: approval or task.

Methods moved as they were from `workflows/interpreter.py`; the handlers stay on the class."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow

from ...request_wording import approval_payload, task_summary
from ..scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_core import WorkflowEngine

    from ...activities import tracker as tracker_activities

from ..interpreter import (
    DECISION_NAMES_ITS_REQUEST,
    HUMAN_CHOICES,
    HUMAN_TASKS,
    HUMAN_TIMEOUT_IS_NO_REFUSAL,
    HUMAN_WAIT_YIELDS_TO_MIGRATION,
    MIGRATION_WAITS_FOR_THE_RESUME,
)
from .base import InterpreterBase
from .helpers import DEFAULT_RETRY, NO_RETRY, InterpreterInput, _decision, wait_signal


class HumansMixin(InterpreterBase):
    """A transition a person decides: approval or task."""

    def _is_stale(self, decision: dict[str, Any]) -> bool:
        """A decision for a request that is no longer the pending one (#1795): ignored and journaled.

        Only a decision that names its request can be stale; one without `request_id` is applied as
        before. The condition first, `patched` next: a history with no such decision never asks."""
        request_id = decision.get("request_id")
        if not request_id or request_id == self.pending_request:
            return False
        if self._answer_resumes(decision):
            return False  # the answer to the question that parked the ticket: the abandon is pending, not it
        if not workflow.patched(DECISION_NAMES_ITS_REQUEST):
            return False
        self.stale_decisions.append(str(request_id))
        workflow.logger.warning(
            "decision ignored: its request is no longer the pending one",
            extra={
                "state": self.state,
                "request_id": request_id,
                "pending_request": self.pending_request,
                "decided_by": decision.get("decided_by"),
            },
        )
        return True

    def _take_decision(self) -> dict[str, Any] | None:
        """The oldest decision that still answers something; the stale ones before it are dropped."""
        while self.decisions:
            decision = self.decisions.popleft()
            if not self._is_stale(decision):
                return decision
        return None

    def _what_is_asked(
        self, engine: WorkflowEngine, transition: Any
    ) -> tuple[str, dict[str, Any], bool, list[Any]]:
        """The request a human step opens: its kind, its payload, whether it is a task, and the transitions
        it offers (more than one only when the state has several human transitions and the marker holds)."""
        is_task = transition.task is not None and workflow.patched(HUMAN_TASKS)
        if is_task:
            kind, payload = (
                "task",
                {
                    "summary": transition.task.title or task_summary(engine.wf, transition),
                    "instructions": transition.task.instructions,
                    "form": transition.task.form,
                    "attest": transition.task.attest,
                },
            )
        else:
            kind, payload = "approval", approval_payload(engine.wf, transition)
        # Every human transition out of the state is offered (#2110, ADR 0320): the request carries the
        # choices, and the decision names the one taken. The condition first, `patched` next: a state with
        # one human transition asks nothing, and its history is the one it was.
        choices = engine.human_choices(self.state, transition, self.last_outputs)
        if len(choices) > 1 and workflow.patched(HUMAN_CHOICES):
            return kind, {**payload, "choices": [_choice(engine, c) for c in choices]}, is_task, choices
        return kind, payload, is_task, [transition]

    async def _wait_human(self, params: InterpreterInput, engine: WorkflowEngine, transition: Any) -> Any:
        self.human_choice = None
        actor = engine.human_of(transition)
        sla_hours = (actor.sla_hours if actor else None) or 24
        kind, payload, is_task, choices = self._what_is_asked(engine, transition)
        request = await self._create_request(
            params,
            transition,
            kind=kind,
            payload=payload,
            sla_hours=sla_hours,
        )
        self.pending_request = request["request_id"]
        timeout = timedelta(hours=transition.timeout_hours or sla_hours * 3)
        reminder_sent = False
        waited = timedelta()
        step = timedelta(hours=1)
        # Asked once, before the first wait: an older history never woke on a migration here.
        yields = workflow.patched(HUMAN_WAIT_YIELDS_TO_MIGRATION)
        # A migration that arrived while the work item is paused, held until the resume (ADR 0308 §6).
        held = False

        def wakes() -> bool:
            return (
                bool(self.decisions)
                or self.stopped
                or self._rerun_playable()
                or (yields and bool(self.migration) and not (held and self.paused))
                or self._awaited_settled()
            )

        while waited < timeout:
            got = await wait_signal(wakes, min(step, timeout - waited))
            if self.stopped:
                return None
            if yields and self.migration:
                # The condition first, `patched` next: a history that never met a migration during a pause
                # asks nothing. Before the marker, the request was closed at once and the migration waited for
                # the resume in the main loop: the work item stood without a request and without its new
                # workflow.
                if self.paused and (held or workflow.patched(MIGRATION_WAITS_FOR_THE_RESUME)):
                    held = True
                else:
                    await self._yield_to_migration()
                    return None
            if self._suspension_left() == timedelta(0):
                # `sandbox.suspend_max_hours` passed: the sandbox goes (the executor's platform
                # deletes it at that instant anyway), and the answer will replay the stage.
                await self._release_suspension()
            await self._look_again_at_awaited()
            if await self._replay_requested():
                return await self._resume("replay requested", self.pending_request, engine=engine)
            if (answered := await self._answer_awaited(engine)) is not None:
                return answered
            decision = self._take_decision()
            if decision is not None:
                return await self._decided(engine, transition, decision, choices, is_task=is_task)
            waited += step
            if not got and not reminder_sent and waited >= timedelta(hours=sla_hours):
                reminder_sent = True
                await self._remind(params, actor, transition)
        return self._timed_out(engine, transition)

    def _timed_out(self, engine: WorkflowEngine, transition: Any) -> Any:
        """Nobody decided in time: the state's `on_timeout` when it has one, else the transition's refusal
        when it has one, else the state again."""
        on_timeout = engine.timeout_state()
        # The condition first, `patched` next: only a history where the two differ gains the marker.
        if transition.on_reject and not (on_timeout and workflow.patched(HUMAN_TIMEOUT_IS_NO_REFUSAL)):
            return engine.after_human(transition, approved=False, reason="no human decision in time")
        return _decision(on_timeout or transition.from_, "no human decision in time")

    async def _decided(
        self,
        engine: WorkflowEngine,
        transition: Any,
        decision: dict[str, Any],
        choices: list[Any],
        *,
        is_task: bool,
    ) -> Any:
        """A person decided: an answer that resumes a suspended step resumes it, any other decision closes
        the request and takes the transition it names."""
        offered = len(choices) > 1
        if self._answer_resumes(decision):
            if self.suspension is not None:
                self.suspension["answered"] = True
            return await self._resume(
                "answered", decision.get("request_id"), decision, self.pending_request, engine=engine
            )
        await execute_on_its_queue(
            tracker_activities.close_human_request,
            {
                "request_id": decision.get("request_id") or self.pending_request,
                "decided_by": decision.get("decided_by", "a person"),
                "decision": decision,
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=DEFAULT_RETRY,
        )
        self.pending_request = None
        approved = bool(decision.get("approved"))
        # What the API read when it recorded the decision: the versions the person approved (S95-12).
        self.accepted_versions = dict(decision.get("outputs") or {})
        taken = _taken(choices, transition, decision) if offered else transition
        if (taken.task is not None if offered else is_task) and approved and decision.get("values"):
            # The task's values are fields: the API has already written them, an action
            # date that depends on them is recomputed here.
            self.fields = {**self.fields, **dict(decision["values"])}
            self.fields_version += 1
        if offered:
            self.human_choice = taken
        return engine.after_human(taken, approved, decision.get("reason") or "")

    async def _yield_to_migration(self) -> None:
        """A re-route (ADR 0123) arrived while a person was asked: the request is closed as superseded
        — it judges no decision, leaves no feedback — a suspended sandbox is released, and the main
        loop migrates (`_migrate_by_definition`)."""
        by = str(self.migration.get("by") or "the platform")
        await execute_on_its_queue(
            tracker_activities.close_human_request,
            {
                "request_id": self.pending_request,
                "decided_by": by,
                "decision": {"approved": False, "superseded": "the work item changed workflow"},
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=DEFAULT_RETRY,
        )
        self.pending_request = None
        await self._release_suspension()

    async def _remind(self, params: InterpreterInput, actor: Any, transition: Any) -> None:
        from tranibor_core import Message

        sla = actor.sla_hours if actor else 24

        await execute_on_its_queue(
            tracker_activities.notify,
            {
                "project_id": params.project_id,
                # The request it reminds of, so the person it waits for is told in person (ADR 0246).
                "request_id": self.pending_request,
                "message": Message(
                    title=f"Reminder: {params.tracker_key} is waiting for a decision",
                    body=f"Transition `{transition.key}` has been waiting for {sla} h.",
                    severity="warning",
                ).model_dump(mode="json"),
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=NO_RETRY,
        )

    async def _create_request(
        self,
        params: InterpreterInput,
        transition: Any,
        *,
        kind: str,
        payload: dict[str, Any],
        sla_hours: int = 24,
    ) -> dict[str, Any]:
        # The scheduling wrapper returns an `Any` where `execute_activity` had a typed overload:
        # going through an annotated name keeps the signature's promise.
        created: dict[str, Any] = await execute_on_its_queue(
            tracker_activities.create_human_request,
            {
                "project_id": params.project_id,
                "work_item_id": params.work_item_id,
                "transition_id": transition.key,
                "kind": kind,
                "payload": payload,
                "sla_hours": sla_hours,
            },
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=DEFAULT_RETRY,
        )
        return created

    async def _request_scope_change(self, params: InterpreterInput, transition: Any, request: Any) -> None:
        await self._create_request(
            params,
            transition,
            kind="scope_change",
            payload={"paths": list(request.paths), "justification": request.justification},
        )


def _choice(engine: WorkflowEngine, transition: Any) -> dict[str, Any]:
    """One transition a person may take, as the request offers it (#2110): its own form for a task."""
    choice: dict[str, Any] = {"transition_id": transition.key, "to": transition.to}
    if transition.task is None:
        return {**choice, "kind": "approval", **approval_payload(engine.wf, transition)}
    return {
        **choice,
        "kind": "task",
        "title": transition.task.title or task_summary(engine.wf, transition),
        "instructions": transition.task.instructions,
        "form": transition.task.form,
        "attest": transition.task.attest,
    }


def _taken(choices: list[Any], first: Any, decision: dict[str, Any]) -> Any:
    """The transition a decision takes: the one it names among the offered, else the first (an older
    sender, a door that names none)."""
    named = decision.get("transition_id")
    return next((choice for choice in choices if choice.key == named), first)
