# SPDX-License-Identifier: Apache-2.0
"""A system transition: guarantees, governed action, fan-out, dates.

Methods moved as they were from `workflows/interpreter.py`; the handlers stay on the class."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

from ...wire_names import read_key
from ..activity_names import named

with workflow.unsafe.imports_passed_through():
    from tranibor_contracts.workflow import transition_effect
    from tranibor_core import WorkflowEngine
    from tranibor_core.dsl.dates import UnreadableDate, due_date
    from tranibor_core.gates import ACTION_SETTLED, GateOutcome
    from tranibor_core.step_effects import CORE_EFFECTS, EFFECT_ACTIVITY, ENTERED, MERGE_CONFLICT, PASSED

    from ...activities import actions as action_activities
    from ...activities import children as children_activities
    from ...activities import step_effects as step_effect_activities

from ..interpreter import CHANGE_SET_MERGE, FAN_OUT, MERGE_CONFLICT_FOLLOWS_ON_FAIL, TRANSITION_ACTIONS
from .base import InterpreterBase
from .helpers import ACTION_REREAD, CHILDREN_REREAD, DEFAULT_RETRY, InterpreterInput, wait_signal
from .refusals import merge_refusal

#: How often a change set's merge asks again while its forge's merge queue holds a member (S58-14).
MERGE_QUEUE_POLL = timedelta(minutes=5)


class SystemMixin(InterpreterBase):
    """A system transition: guarantees, governed action, fan-out, dates."""

    async def _run_system(self, params: InterpreterInput, engine: WorkflowEngine, transition: Any) -> Any:
        key = transition.key
        attempt = self.attempts[key]
        self.attempts[key] = attempt + 1

        if transition.spawn is not None and workflow.patched(FAN_OUT):
            return await self._run_spawn(params, engine, transition)
        if transition.action is not None and workflow.patched(TRANSITION_ACTIONS):
            return await self._run_action(params, engine, transition, attempt + 1)

        # What the platform does is WRITTEN (`does`, #175); a workflow published before carried it in
        # the target state's name, and is still read that way: a recorded history replays identically.
        effect = transition_effect(transition)
        # An extension's effect (ADR 0181): one activity decides, in the worker, whether it runs now or
        # once the gates have passed. The core's two keep their own activities below, called by the names
        # recorded histories carry (`EFFECT_ACTIVITY`, registered by the `software-delivery` plugin's
        # extension), so a recorded history (none names another effect) replays unchanged.
        later = False
        if effect is not None and effect not in CORE_EFFECTS:
            entered = await self._step_effect(params, transition, effect, ENTERED, attempt + 1)
            if not entered["ok"]:
                refused = GateOutcome(f"does:{effect}", False, detail=str(entered.get("detail", "")))
                return engine.after_gates(transition, [refused], self._counted_attempts(key))
            later = bool(entered.get("later"))
        if effect == "open_pr":
            try:
                # `draft` only when the transition asks for one (S51-11): every other transition
                # schedules the same input as before, so a recorded history replays unchanged.
                draft = transition.pull_request is not None and transition.pull_request.draft
                await self._call(
                    EFFECT_ACTIVITY["open_pr"],
                    {
                        "project_id": params.project_id,
                        "work_item_id": params.work_item_id,
                        **({"draft": True} if draft else {}),
                    },
                    start_to_close_timeout=timedelta(minutes=3),
                    retry_policy=DEFAULT_RETRY,
                )
            except ActivityError as error:
                escalated = await self._no_branch_refused(params, engine, transition, error)
                if escalated is None:
                    raise
                return escalated
        outcomes = await self._gates(params, transition, self.current_run or self.last_run or "")
        if effect == "merge_pr" and all(not o.blocking and not o.pending for o in outcomes):
            ended, decision = await self._merge(params, engine, transition)
            if ended:
                return decision
        if later and all(not o.blocking and not o.pending for o in outcomes):
            done = await self._step_effect(params, transition, str(effect), PASSED, attempt + 1)
            if not done["ok"]:
                outcomes = [
                    *outcomes,
                    GateOutcome(f"does:{effect}", False, detail=str(done.get("detail", ""))),
                ]
        return engine.after_gates(transition, outcomes, self._counted_attempts(key))

    async def _merge(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any
    ) -> tuple[bool, Any]:
        """The merge of a transition whose gates passed: `(False, None)` once merged, and the transition
        goes on as before; `(True, decision)` when it ends otherwise — escalated after a change merged in
        part or after a refusal that merged nothing (ADR TRANIBOR-11), or `None` for a work item stopped while
        a merge queue held a member (ADR 0275 §7)."""
        try:
            merged = await self._merge_pr(params)
            # The condition first, `patched` next: only a change of several repositories, one member
            # of which a merge queue holds, answers `pending`.
            if isinstance(merged, dict) and merged.get("pending") and workflow.patched(CHANGE_SET_MERGE):
                settled, detail = await self._merge_queue_polled(params, transition, merged)
                if settled == "stopped":
                    return True, None
                if settled == "timed_out":
                    return True, await self._merge_queue_timed_out(params, engine, transition, detail)
        except ActivityError as error:
            conflicted = self._merge_conflicted(engine, transition, error)
            if conflicted is not None:
                return True, conflicted
            escalated = await self._partially_merged(params, engine, transition, error)
            refusal = merge_refusal(transition, error)
            if escalated is None and refusal is not None:
                escalated = await self._refusal_escalates(params, engine, transition, error, refusal)
            if escalated is None:
                raise
            return True, escalated
        return False, None

    def _merge_conflicted(self, engine: WorkflowEngine, transition: Any, error: ActivityError) -> Any:
        """The forge refused the merge on a conflict with the base branch (ADR 0315): judged as a failing
        `mergeable` guarantee, so the work item follows the transition's `on_fail` — the step that merges
        the base branch and resolves the conflicts — with its attempts counted, and escalates once they are
        spent. `None` for any other error, and for a history recorded before the marker."""
        cause = error.cause
        if not (isinstance(cause, ApplicationError) and cause.type == MERGE_CONFLICT):
            return None
        if not workflow.patched(MERGE_CONFLICT_FOLLOWS_ON_FAIL):
            return None
        refused = GateOutcome("mergeable", False, detail=str(cause.message)[:300])
        return engine.after_gates(transition, [refused], self._counted_attempts(transition.key))

    async def _merge_pr(self, params: InterpreterInput) -> Any:
        """`enqueue_merge`, scheduled with the input every recorded history carries."""
        return await self._call(
            EFFECT_ACTIVITY["merge_pr"],
            {"project_id": params.project_id, "work_item_id": params.work_item_id},
            start_to_close_timeout=timedelta(minutes=3),
            retry_policy=DEFAULT_RETRY,
        )

    async def _merge_queue_polled(
        self, params: InterpreterInput, transition: Any, answer: dict[str, Any]
    ) -> tuple[str, str]:
        """A member of the change set waits in its forge's merge queue: the merge is asked again every
        `MERGE_QUEUE_POLL` — the members merged are skipped, the next ones merge once it lands — until
        nothing is pending (`merged`), the work item is stopped (`stopped`), or the transition's timeout
        (24 h without one) is spent (`timed_out`, with what the last answer said)."""
        deadline = timedelta(hours=transition.timeout_hours or 24)
        waited = timedelta()
        while answer.get("pending"):
            if waited >= deadline:
                return "timed_out", str(answer.get("detail") or "")
            await wait_signal(lambda: self.stopped, MERGE_QUEUE_POLL)
            if self.stopped:
                return "stopped", ""
            waited += MERGE_QUEUE_POLL
            answer = await self._merge_pr(params)
        return "merged", ""

    async def _merge_queue_timed_out(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, detail: str
    ) -> Any:
        """The merge queue kept a member past the transition's timeout: the work item escalates with what
        merged and what did not, as after a refusal."""
        reason = f"the merge queue did not merge in time: {detail}"
        decision = engine.escalate(transition, reason[:300])
        if decision.next_state == engine.question_state():
            await self._create_request(
                params,
                transition,
                kind="approval",
                payload={
                    "question": f"`{transition.key}` merged part of the change: {reason}",
                    "options": [],
                    "summary": reason,
                    "reason": "partially_merged",
                },
            )
        return decision

    async def _step_effect(
        self, params: InterpreterInput, transition: Any, effect: str, moment: str, attempt: int
    ) -> dict[str, Any]:
        """An extension's step effect at one moment of its transition (`run_step_effect`)."""
        answer: dict[str, Any] = await self._call(
            step_effect_activities.run_step_effect,
            {
                "effect": effect,
                "moment": moment,
                "project_id": params.project_id,
                "work_item_id": params.work_item_id,
                "transition": transition.key,
                "attempt": attempt,
                "workflow_id": workflow.info().workflow_id,
            },
            start_to_close_timeout=timedelta(minutes=3),
            retry_policy=DEFAULT_RETRY,
        )
        return answer

    async def _run_action(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, attempt: int
    ) -> Any:
        """A transition with an action (ADR 0035, S20-05): wait for its date, propose it, wait until
        it is SETTLED (decided by a person or by the policy, then played by its `ActionWorkflow`,
        never here), and judge `action_succeeded` with the other guarantees."""
        spec = transition.action
        if spec.not_before and not await self._wait_for_the_date(spec.not_before):
            return None  # stopped, or a migration to apply: the loop sees to it
        proposed = await self._call(
            named(
                action_activities.propose_transition_action, action_activities.proposer_l_action_de_transition
            ),
            {
                "project_id": params.project_id,
                "work_item_id": params.work_item_id,
                "transition": transition.key,
                "attempt": attempt,
                "workflow_id": workflow.info().workflow_id,
                "action": spec.model_dump(mode="json", by_alias=True, exclude_none=True),
                # The decision that led straight here, if one did (ADR 0391 point 7). Absent otherwise, so
                # the input is the one every recorded history holds.
                **({"decided_by_request": self.entered_by} if self.entered_by else {}),
            },
            # A planned effect reads the system it will write to before the action is proposed (ADR 0302).
            start_to_close_timeout=timedelta(minutes=3),
            retry_policy=DEFAULT_RETRY,
        )
        refusal = read_key(proposed, "refusal")
        if refusal:
            refusal_outcome = GateOutcome(
                "action_succeeded", False, detail=f"the action cannot be proposed: {refusal}"
            )
            return engine.after_gates(transition, [refusal_outcome], self._counted_attempts(transition.key))
        action_id, action_status = str(proposed["action_id"]), str(proposed["status"])
        self.current_action = action_id
        while action_status not in ACTION_SETTLED and not self.stopped:
            await wait_signal(lambda: action_id in self.settled_actions or self.stopped, ACTION_REREAD)
            if action_id in self.settled_actions:
                action_status = self.settled_actions.pop(action_id)
            elif not self.stopped:
                reread = await self._call(
                    named(action_activities.action_state, action_activities.etat_de_l_action),
                    action_id,
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=DEFAULT_RETRY,
                )
                action_status = str(reread["status"])
        self.current_action = None
        if self.stopped:
            return None
        other_gates = transition.model_copy(
            update={"gates": [g for g in transition.gates if g.name != "action_succeeded"]}
        )
        outcomes = await self._gates(params, other_gates, self.last_run or "")
        return engine.after_action(
            transition, action_status, outcomes, self._counted_attempts(transition.key)
        )

    async def _run_spawn(self, params: InterpreterInput, engine: WorkflowEngine, transition: Any) -> Any:
        """A fan-out and its join (S38-12, ADR 0057): open the children, then wait until every one is
        settled — woken by `child_settled`, re-reading them every `CHILDREN_REREAD` in case a signal
        is lost —, and judge the join with the transition's other gates. Opening is idempotent (the
        children's keys are the parent's with a rank): a migration or a retry finds them again."""
        spec = transition.spawn.model_dump(mode="json")
        opened = await self._call(
            children_activities.spawn_children,
            {
                "project_id": params.project_id,
                "work_item_id": params.work_item_id,
                "workflow_id": workflow.info().workflow_id,
                "spawn": spec,
            },
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=DEFAULT_RETRY,
        )
        if opened.get("refused"):
            refused = GateOutcome(
                "children_settled", False, detail=f"the children cannot be opened: {opened['refused']}"
            )
            return engine.after_gates(transition, [refused], self._counted_attempts(transition.key))
        children = list(opened["children"])
        while not self.stopped and self.workflow_override is None:
            seen = self.children_settled
            state = await self._call(
                children_activities.children_state,
                {"work_item_id": params.work_item_id, "children": children, "spawn": spec},
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=DEFAULT_RETRY,
            )
            if not state["pending"]:
                break
            self.waiting = f"{len(state['pending'])} of {len(children)} child work items not settled"
            await wait_signal(
                lambda seen=seen: (
                    self.children_settled != seen or self.stopped or self.workflow_override is not None
                ),
                CHILDREN_REREAD,
            )
        self.waiting = None
        if self.stopped or self.workflow_override is not None:
            return None  # stopped, or a migration to apply: the loop sees to it
        joined = GateOutcome("children_settled", bool(state["passed"]), detail=str(state["detail"]))
        outcomes = await self._gates(params, transition, self.last_run or "")
        return engine.after_gates(transition, [joined, *outcomes], self._counted_attempts(transition.key))

    async def _wait_for_the_date(self, expression: str) -> bool:
        """Wait for `not_before`, RECOMPUTED at every change of the fields: moving the date re-arms
        the timer, bringing it before the present time makes it leave. A missing or unreadable
        field: we wait for it to be filled in, we do not leave without a date. False when the
        ticket stops or a migration interrupts it."""
        while not self.stopped and self.workflow_override is None:
            seen_version = self.fields_version
            try:
                target = due_date(expression, self.fields)
            except UnreadableDate:
                target = None
            now = workflow.now()
            if target is not None and target <= now:
                if self.paused:  # the date passed during a pause: we wait for the resumption
                    await workflow.wait_condition(
                        lambda: not self.paused or self.stopped or self.workflow_override is not None
                    )
                    continue
                self.waiting = None
                return True
            self.waiting = target.isoformat() if target is not None else f"{expression} (unknown)"
            await wait_signal(
                lambda seen_version=seen_version: (
                    self.fields_version != seen_version or self.stopped or self.workflow_override is not None
                ),
                (target - now) if target is not None else None,
            )
        self.waiting = None
        return False
