# SPDX-License-Identifier: Apache-2.0
"""The stage of an agent, a job or a decision: prepare, start, await, decide.

Methods moved as they were from `workflows/interpreter.py`; the handlers stay on the class."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError

from ..places import ENDED_ALREADY, prepared_with_a_place
from ..scheduling import execute_on_its_queue, where_it_waits

with workflow.unsafe.imports_passed_through():
    from tranibor_contracts import StageResult, StageStatus
    from tranibor_contracts.enums import RunCredential
    from tranibor_core import WorkflowEngine
    from tranibor_core.decision_ledger import declares_a_confidence
    from tranibor_core.dsl.measured import carries_measured_outputs, stage_outputs
    from tranibor_core.exit_codes import PLATFORM_ERROR
    from tranibor_core.gates import unchanged_run
    from tranibor_core.lent_choice import ORGANISATION
    from tranibor_core.placement import PLATFORM
    from tranibor_core.run_stop import STOPPED_BY_A_PERSON, stopped_by_a_person
    from tranibor_core.subscription_stop import stopped_on_its_subscription, subscription_question

    from ...activities import decision as decision_activities
    from ...activities import stage as stage_activities
    from ...activities.interpretation import (
        message_of,
    )
    from ...activities.stand_ins import RUN_ARTIFACTS

from ..interpreter import (
    ALREADY_FIXED_ON_EVIDENCE,
    AWAIT_RUN_COVERS_ITS_QUEUE,
    BUDGET_NEVER_RETRIES,
    BUDGET_RESERVATION,
    DECISION_LEDGER,
    DECLARED_OUTPUTS_REQUIRED,
    DIFF_BESIDE_THE_SPEND,
    IDENTICAL_FAILURE_ESCALATES,
    MEASURED_OUTPUTS_FOR_WHEN,
    PLATFORM_ERROR_GIVES_THE_ATTEMPT_BACK,
    PLATFORM_RETRIES,
    PREFERRED_FALLS_BACK_TO_THE_PLATFORM,
    RUN_STOPPED_GOES_TO_A_PERSON,
    STORED_DOCUMENT,
    SUBSCRIPTION_HANDS_OVER,
    SUBSCRIPTION_NEVER_RETRIES,
    SUBSCRIPTION_OUTSIDE_THE_WORK_ITEM_BUDGET,
    SUSPEND_AROUND_HUMAN,
    TICKET_SPEND_FROM_LEDGER,
    _attempts_ceiling,
)
from .base import InterpreterBase
from .helpers import DEFAULT_RETRY, NO_RETRY, POLL_RETRY, InterpreterInput
from .outage import FOLLOWED_WITHIN

#: What `_not_an_attempt` answers for a run its stage decides on.
GOES_ON = object()


def _optional_outputs(transition: Any) -> dict[str, Any]:
    """The step's `optional_outputs` for its stage plan (ADR 0331, amendment of 2026-12-21), only when it
    declares some: a step without one hands its activity the very payload it did before, and its history
    replays."""
    return {"optional_outputs": list(transition.optional_outputs)} if transition.optional_outputs else {}


def _start_input(
    params: Any, engine: WorkflowEngine, transition: Any, prepared: dict[str, Any]
) -> dict[str, Any]:
    """What `start_run` is given: the prepared stage input, and the services this step alone declares
    (ADR 0312 §2, amendment of 2026-12-22). Only a workflow version that writes `services:` on an actor
    carries them, and none could before the key existed: a recorded history's activity input is unchanged."""
    start: dict[str, Any] = {
        "project_id": params.project_id,
        "work_item_id": params.work_item_id,
        "stage_input": prepared["stage_input"],
    }
    if step_services := engine.services_of(transition):
        start["services"] = step_services
    return start


class StagesMixin(InterpreterBase):
    """The stage of an agent or a job: prepare, start, await, decide."""

    def _waits_for_a_place(self, run_id: str) -> None:
        self.current_run = run_id

    async def _prepare(self, stage: dict[str, Any]) -> dict[str, Any]:
        prepared: dict[str, Any] = await self._call(
            stage_activities.prepare_stage,
            stage,
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=DEFAULT_RETRY,
        )
        return prepared

    def _prompt_documents_rule(self) -> dict[str, Any]:
        """The spec and the plan reach the prompt only when the step declares them (#909); absent, both are
        embedded as before, for a work item whose interpreter started before `prompt-documents-declared`."""
        return {"documents_declared": True} if self.prompt_documents_declared else {}

    async def _run_stage(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, context: dict[str, Any]
    ) -> Any:
        if engine.agent_of(transition) is None and engine.job_of(transition) is None:
            return engine.retry_or_escalate(
                transition, self._counted_attempts(transition.key), "agent actor not found"
            )
        key = transition.key
        resumed = await self._resume_suspension(params, key)
        queued_at_start = False
        if resumed is not None:
            run_id, started = resumed
            budget = started["budget"]
            self.current_run = run_id
            # It was suspended because its executor can: asked again, it is suspended again.
            capabilities = ["resume", "suspend"]
        else:
            attempt = self.attempts[key]
            self.attempts[key] = attempt + 1

            stage = {
                "project_id": params.project_id,
                "work_item_id": params.work_item_id,
                "transition_id": key,
                "from_state": transition.from_,
                "to_state": transition.to,
                "actor": transition.by or "",
                "attempt": attempt + 1,
                "outputs": list(transition.outputs),
                "inputs": list(transition.inputs),
                "output_types": dict(transition.output_types),
            }
            stage |= _optional_outputs(transition)
            stage |= engine.run_request(transition)
            stage |= self._prompt_documents_rule()
            stage |= self._placed_on_the_platform(key)
            try:
                # Beyond its organisation's limit of agents at work, the run waits here (ADR 0379).
                prepared = await prepared_with_a_place(
                    lambda: self._prepare(stage), params.project_id, self._waits_for_a_place
                )
            except ActivityError as error:
                self.current_run = None  # a run that waited and was then refused is no run any more
                escalated = await self._configuration_refused(params, engine, transition, error)
                if escalated is None:
                    raise
                return escalated
            if prepared.get("refused") and workflow.patched(BUDGET_RESERVATION):
                self.current_run = None
                refused = prepared["refused"]
                return await self._refused(
                    params, engine, transition, str(refused["reason"]), str(refused["detail"])
                )
            run_id = prepared["run_id"]
            self.current_run = run_id
            started, escalated = await self._start(params, engine, transition, prepared)
            if escalated is not None:
                return escalated
            budget = prepared["stage_input"]["budget"] if "stage_input" in prepared else ENDED_ALREADY
            capabilities = list(started.get("capabilities") or [])
            queued_at_start = bool(started.get("queued"))
        # A run queued at its start (an offer waiting for its person's runner, a Job waiting for a slot)
        # waits its queue bound before its budget's time begins (`await_run`, ADR 0262 §6): the activity is
        # given both, or Temporal ends the wait first and the run never closes at its bound. The condition
        # first, `patched` next: a history whose run started at once never asks.
        queue_minutes = (
            int(stage_activities.QUEUE_MAX_MINUTES)
            if queued_at_start and workflow.patched(AWAIT_RUN_COVERS_ITS_QUEUE)
            else 0
        )
        # Apart from the activities that prepare and start the other runs, where its start says so (ADR 0371).
        # A wait nobody takes there, after a rollback, comes back to `executor` (`_call`).
        waits_on = where_it_waits(started)
        if waits_on:
            waits_on["schedule_to_start_timeout"] = FOLLOWED_WITHIN
        awaited = await self._call(
            stage_activities.await_run,
            {
                "project_id": params.project_id,
                "run_id": run_id,
                "timeout_minutes": int(budget["max_minutes"]) + 10,
            },
            start_to_close_timeout=timedelta(minutes=int(budget["max_minutes"]) + 20 + queue_minutes),
            # GLOBAL bound, all attempts included: without it, twenty resumptions of a
            # two-hour wait would make a ticket that never dies.
            schedule_to_close_timeout=timedelta(minutes=int(budget["max_minutes"]) + 90 + queue_minutes),
            heartbeat_timeout=timedelta(minutes=5),
            retry_policy=POLL_RETRY,
            **waits_on,
        )
        # A recorded activity result: read whatever extensions are installed (ADR 0098 §4), so a history
        # holding a plugin's finding type replays without the plugin.
        result = StageResult.model_validate(awaited["result"], context=STORED_DOCUMENT)
        # The run's diff is collected beside its spend and outcome (S101-03, ADR 0328): two queues, two
        # workers, and nothing one writes is read by the other. A run a person stopped, or one the platform
        # failed before its agent started, has no diff to collect. The condition first, `patched` next.
        beside = (
            asyncio.ensure_future(self._collect_the_diff(params, run_id))
            if not stopped_by_a_person(result)
            and result.reason != PLATFORM_ERROR
            and workflow.patched(DIFF_BESIDE_THE_SPEND)
            else None
        )
        spend = await self._close_the_run(params, run_id, awaited["result"])
        # A person stopped the run, the platform failed it before its agent started, or no machine of its work
        # owner's runner claimed it: no diff, no gates, no attempt of the stage (`_not_an_attempt`).
        if (
            ended := await self._not_an_attempt(params, engine, transition, result, run_id, spend)
        ) is not GOES_ON:
            return ended
        if beside is not None:
            await beside
        else:
            await self._collect_the_diff(params, run_id)
        self.current_run = None
        self.last_run = run_id  # `system` transitions evaluate their gates on this run
        # What the stage answered: the next selection reads it (S48-01). Taken from the result the
        # activity returned, so a replay reads the same values.
        chose_this_step = self.last_outputs, self.last_stage
        self.last_outputs = self._outputs_of(result)
        self.last_stage = transition.key

        outcomes = await self._gates(params, transition, run_id)

        # Read before the work item's budget rewrites a spent work item's result as `budget`: a
        # subscription stop still names its own remedy (sign in again, or the plan's reset time), which the
        # budget's request does not.
        as_it_ended = result
        result = self._within_the_work_item_budget(result, spend, context)
        for request in result.scope_changes_requested:
            await self._request_scope_change(params, transition, request)

        # Signed out, or at its limit, its person's subscription stopped the run (ADR 0264 §8): a retry would
        # meet the same, and the organisation's gateway is not the person's to spend. The condition first,
        # `patched` next: a history without such a result never asks.
        if stopped_on_its_subscription(as_it_ended) and workflow.patched(SUBSCRIPTION_NEVER_RETRIES):
            handed = self._handed_over(engine, transition, as_it_ended, spend, chose_this_step)
            return handed or await self._subscription_stopped(params, engine, transition, as_it_ended, run_id)
        if (
            result.reason == "budget"
            and result.status is not StageStatus.DONE
            and workflow.patched(BUDGET_NEVER_RETRIES)
        ):
            # A person decides; the ticket is parked, and a request tells them why.
            result = result.model_copy(update={"status": StageStatus.NEEDS_HUMAN})
            decision = engine.after_budget_exceeded(transition, result.summary[:200])
        else:
            outcomes = await self._ci_for_unrun_tests(params, engine, transition, result, run_id, outcomes)
            decision = engine.after_stage(
                transition,
                result,
                self._counted_attempts(key),
                outcomes,
                require_outputs=workflow.patched(DECLARED_OUTPUTS_REQUIRED),
                ceiling=_attempts_ceiling(context, engine.agent_of(transition)),
            )
            decision = self._identical_failure(engine, transition, result, decision)
            decision = await self._already_fixed(params, engine, transition, result, run_id, decision)
        if decision.next_state == engine.question_state() and result.status is StageStatus.NEEDS_HUMAN:
            await self._ask_the_person(params, transition, result, run_id)
            if (
                (result.questions or self.awaited is not None)
                and {"suspend", "resume"} <= set(capabilities)
                and workflow.patched(SUSPEND_AROUND_HUMAN)
            ):
                await self._suspend(params, run_id, key)
        return decision

    async def _start(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, prepared: dict[str, Any]
    ) -> tuple[dict[str, Any], Any]:
        """What `start_run` answered, and the escalation of a start refused, `None` otherwise. A run that
        ended while it waited for its place is not started: `await_run` reads its end."""
        if prepared.get("ended"):
            return {}, None
        try:
            started = await self._call(
                stage_activities.start_run,
                _start_input(params, engine, transition, prepared),
                start_to_close_timeout=timedelta(minutes=5),
                retry_policy=DEFAULT_RETRY,
            )
        except ActivityError as error:
            escalated = await self._start_refused(params, engine, transition, error)
            if escalated is None:
                raise
            self.current_run = None  # closed `failed` by `start_run`; nothing runs
            return {}, escalated
        return dict(started or {}), None

    async def _collect_the_diff(self, params: InterpreterInput, run_id: str) -> None:
        """The run's diff, filed in its result (`collect_run_artifacts`). It is what the front end SHOWS, not
        what the ticket depends on: a failure here (SCM unreachable, a project without a repository on a late
        image) must not kill a stage that has just succeeded, as it did to RH-1 on 2026-09-24."""
        try:
            await execute_on_its_queue(
                RUN_ARTIFACTS,
                {"project_id": params.project_id, "work_item_id": params.work_item_id, "run_id": run_id},
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=NO_RETRY,
            )
        except ActivityError as exc:
            workflow.logger.warning("run diff not collected: %s", message_of(exc))

    async def _not_an_attempt(
        self,
        params: InterpreterInput,
        engine: WorkflowEngine,
        transition: Any,
        result: StageResult,
        run_id: str,
        spend: dict[str, Any],
    ) -> Any:
        """What follows a run that is no attempt of its stage; `GOES_ON` for any other, the stage decides.

        A person stopped the run (ADR 0142 §2): its spend is booked and its outcome recorded, and nothing else
        of a finished stage applies (no diff, no gates, no retry). The platform failed it before its agent
        started (#3233): the stage runs again, at most `PLATFORM_RETRIES` times. A `preferred` run no machine
        of its work owner's runner claimed, its offer withdrawn unclaimed (#2664): it never ran, and the stage
        runs again on the platform. The condition first, `patched` next: a history without such a result or
        answer never asks."""
        if stopped_by_a_person(result) and workflow.patched(RUN_STOPPED_GOES_TO_A_PERSON):
            self.current_run = None
            return await self._run_stopped(params, engine, transition, result, run_id)
        if (
            result.reason == PLATFORM_ERROR
            and self.platform_retries[transition.key] < PLATFORM_RETRIES
            and workflow.patched(PLATFORM_ERROR_GIVES_THE_ATTEMPT_BACK)
        ):
            self.current_run = None
            return self._platform_error(engine, transition, result)
        if spend.get("falls_back") == PLATFORM and workflow.patched(PREFERRED_FALLS_BACK_TO_THE_PLATFORM):
            self.current_run = None
            return self._falls_back(engine, transition, result)
        return GOES_ON

    def _platform_error(self, engine: WorkflowEngine, transition: Any, result: StageResult) -> Any:
        """A run the platform failed before its agent started (#3233): the agent did nothing, so the attempt
        is given back and the stage runs again from where it started. No failure to compare the next one
        with, and the outputs that chose this step stay as they were (it never reached them)."""
        key = transition.key
        self.platform_retries[key] += 1
        self.attempt_resets[key] = min(self.attempt_resets[key] + 1, self.attempts[key])
        self.failure_signatures.pop(key, None)
        retried = f"{self.platform_retries[key]}/{PLATFORM_RETRIES}"
        return engine.after_platform_error(
            transition, f"platform error, retried ({retried}): {result.summary[:200]}"
        )

    @staticmethod
    def _outputs_of(result: StageResult) -> dict[str, Any] | None:
        """What the next selection reads of a stage: its outputs, and the ones the runner measured on its
        own commits (ADR 0329 §1), never an agent's value under a measured name. The condition first,
        `patched` next: a result that names no measured output is read as before."""
        if carries_measured_outputs(result) and workflow.patched(MEASURED_OUTPUTS_FOR_WHEN):
            return stage_outputs(result)
        return result.outputs.model_dump(mode="json", exclude_none=True) or None

    async def _close_the_run(self, params: InterpreterInput, run_id: str, result: dict[str, Any]) -> Any:
        """The run is over: its spend booked (the ticket's spend read back from the ledger) and its
        outcome recorded. The spend as `collect_spend` answered it."""
        spend = await self._call(
            stage_activities.collect_spend,
            {"project_id": params.project_id, "run_id": run_id},
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=DEFAULT_RETRY,
        )
        if "ticket_cost_usd" in spend and workflow.patched(TICKET_SPEND_FROM_LEDGER):
            self.cost_usd = float(spend["ticket_cost_usd"])  # the ledger: models AND tools
        else:
            self.cost_usd += float(spend.get("cost_usd", 0.0))
        recorded = await self._call(
            stage_activities.record_run_outcome,
            {"project_id": params.project_id, "run_id": run_id, "result": result},
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=DEFAULT_RETRY,
        )
        self.accepted_versions = dict((recorded or {}).get("outputs") or {})  # if its result is (S95-12)
        return spend

    async def _run_stopped(
        self,
        params: InterpreterInput,
        engine: WorkflowEngine,
        transition: Any,
        result: StageResult,
        run_id: str,
    ) -> Any:
        """The stage of a run a person stopped goes to a person (ADR 0142 §2). The attempt it spent
        is given back, so a person's replay is not refused for want of attempts, and the work item
        waits with "run stopped by <who>: <reason>": it parks where an escalation parks it, and a
        request asks the person when that is the question state; with nowhere to park, it holds where
        it is, paused, until a person resumes or stops it. A work item stopped meanwhile (its `stop`
        stops its run, §3) ends as a stop does: `None`, and the main loop sees `stopped`."""
        key = transition.key
        self.attempt_resets[key] = min(self.attempt_resets[key] + 1, self.attempts[key])
        self.failure_signatures.pop(key, None)  # a stop is no failure to compare the next one with
        if self.stopped:
            return None
        decision = engine.escalate(transition, result.summary[:300])
        if decision.next_state == transition.from_:
            self.paused = True  # replaying the stage now would be the retry the person did not want
        elif decision.next_state == engine.question_state():
            await self._create_request(
                params,
                transition,
                kind="approval",
                payload={
                    "question": f"{result.summary}. Replay the stage, stop the work item or move it on.",
                    "options": [],
                    "summary": result.summary,
                    "run_id": run_id,
                    "reason": STOPPED_BY_A_PERSON,
                },
            )
        return decision

    def _within_the_work_item_budget(
        self, result: StageResult, spend: dict[str, Any], context: dict[str, Any]
    ) -> StageResult:
        """The stage's result, or a person's decision with the reason `budget` once the work item has spent
        more than its budget (ADR 0047). No activity: the same decision on a replay.

        A run on its work owner's own subscription keeps its result (ADR 0264 §7): what the work item spent is
        what earlier gateway runs spent, and no USD cap counts a run that spent none of it. The condition
        first, `patched` next: a history without such a run never asks."""
        ticket_budget = float(spend.get("ticket_budget_usd") or context.get("ticket_budget_usd", 0.0))
        if self.cost_usd > ticket_budget > 0:
            if spend.get("credential") == RunCredential.SUBSCRIPTION.value and workflow.patched(
                SUBSCRIPTION_OUTSIDE_THE_WORK_ITEM_BUDGET
            ):
                return result
            return result.model_copy(
                update={
                    "status": StageStatus.NEEDS_HUMAN,
                    "reason": "budget",
                    "summary": f"{result.summary} (work item budget exceeded)",
                }
            )
        return result

    def _handed_over(
        self,
        engine: WorkflowEngine,
        transition: Any,
        result: StageResult,
        spend: dict[str, Any],
        chose_this_step: tuple[dict[str, Any] | None, str | None],
    ) -> Any:
        """The stage runs again at once where its person chose the organisation's gateway for the subscription
        they lent (ADR 0303 §4, what `collect_spend` answers); placement puts that run on the gateway. The
        attempt is given back: the stage did not fail. So are the outputs that chose this step among the
        state's transitions (`when`): the stopped run's, usually none, would choose another. None where its
        person is asked instead. The condition first, `patched` next."""
        if spend.get("on_stop") != ORGANISATION or not workflow.patched(SUBSCRIPTION_HANDS_OVER):
            return None
        key = transition.key
        self.attempt_resets[key] = min(self.attempt_resets[key] + 1, self.attempts[key])
        self.failure_signatures.pop(key, None)  # the next run is on another credential
        self.last_outputs, self.last_stage = chose_this_step
        return engine.after_subscription_handed_over(
            transition, f"{result.reason}: the stage runs again on the organisation's gateway"
        )

    def _falls_back(self, engine: WorkflowEngine, transition: Any, result: StageResult) -> Any:
        """The stage runs again at once, on the platform (#2664, ADR 0262 §9): its last run was offered to its
        work owner's runner under `preferred`, and no machine of theirs claimed it within
        `prefer_wait_minutes`. The attempt is given back (the run never ran), and the outputs that chose
        this step are kept: the unclaimed run answered none."""
        key = transition.key
        self.attempt_resets[key] = min(self.attempt_resets[key] + 1, self.attempts[key])
        self.failure_signatures.pop(key, None)  # the next run is elsewhere
        self.to_the_platform.add(key)
        return engine.after_runner_unclaimed(
            transition, f"{result.reason}: no machine of the runner claimed it, it runs on the platform"
        )

    def _placed_on_the_platform(self, key: str) -> dict[str, Any]:
        """What the stage's next preparation is told when its last run's offer was withdrawn unclaimed from
        the work owner's runner (#2664): nothing otherwise, so a payload recorded before is the same."""
        if key not in self.to_the_platform:
            return {}
        self.to_the_platform.discard(key)
        return {"runner_unclaimed": True}

    async def _subscription_stopped(
        self,
        params: InterpreterInput,
        engine: WorkflowEngine,
        transition: Any,
        result: StageResult,
        run_id: str,
    ) -> Any:
        """The stage of a run its person's subscription stopped goes to that person, never to a retry (ADR
        0264 §8): a person's decision, as a budget stop is. The work item waits in the question state, else
        where a failed stage escalates (`after_subscription_stopped`), and in the question state a request
        names the remedy: sign in again on their runner, or replay the stage once the plan resets, at the
        time the CLI's words give. With nowhere to go, it holds where it is, paused, until a person resumes
        it: replaying the stage now would be the retry that meets the same stop."""
        decision = engine.after_subscription_stopped(transition, f"{result.reason}: {result.summary[:200]}")
        if decision.next_state == transition.from_:
            self.paused = True
        elif decision.next_state == engine.question_state():
            await self._create_request(
                params,
                transition,
                kind="approval",
                payload={
                    "question": subscription_question(result),
                    "options": [],
                    "summary": result.summary,
                    "run_id": run_id,
                    "reason": result.reason,
                },
            )
        return decision

    async def _already_fixed(
        self,
        params: InterpreterInput,
        engine: WorkflowEngine,
        transition: Any,
        result: Any,
        run_id: str,
        decision: Any,
    ) -> Any:
        """A step that succeeded without changing anything (S22-47, #539): when its state declares an
        "already fixed" exit, that exit's guarantees are read on this run. Proven, the work item ends
        there — no test, review or pull request on an empty change; unproven, the step escalates
        with what the evidence lacks, and a person decides. Any other step keeps its decision."""
        if decision.next_state != transition.to or decision.escalated or decision.retried:
            return decision
        exit_ = engine.already_fixed_exit(transition.from_)
        # The condition first, `patched` next: a history without such an exit never asks.
        if exit_ is None or not unchanged_run(result) or not workflow.patched(ALREADY_FIXED_ON_EVIDENCE):
            return decision
        outcomes = await self._gates(params, exit_, run_id)
        decided = engine.after_unchanged_stage(transition, exit_, outcomes)
        if decided.escalated and decided.next_state == engine.question_state():
            await self._create_request(
                params,
                transition,
                kind="approval",
                payload={
                    "question": f"`{transition.key}` changed nothing: {decided.reason}. Close the work "
                    "item if it is already fixed, or replay the implementation.",
                    "options": [],
                    "summary": result.summary,
                    "run_id": run_id,
                    "reason": "no_change_unproven",
                },
            )
        return decided

    # ───────────────────────── the decision ledger (ADR 0121 §6) ─────────────────────────

    def _recorded_run(self, kind: str, transition: Any, decision: Any) -> str | None:
        """The run whose ledger records wait for the next transition: a decision step, or an agent
        that declared a confidence, whose outcome moved the work item where the step leads."""
        if (
            kind not in ("agent", "decision")
            or decision.escalated
            or decision.next_state != transition.to
            or not declares_a_confidence(self.last_outputs)
        ):
            return None
        return self.last_run

    async def _note_transition_taken(self, params: InterpreterInput, transition: Any) -> None:
        """The state the transition selected after a recorded step leads to, on the step's records.
        Nothing selected (the work item waits for a move from outside): nothing is written."""
        run_id, self.ledger_run = self.ledger_run, None
        # The condition first, `patched` next: a history without a recorded step never asks.
        if run_id is None or transition is None or not workflow.patched(DECISION_LEDGER):
            return
        await self._call(
            decision_activities.note_transition_taken,
            {"project_id": params.project_id, "run_id": run_id, "transition": transition.to},
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=DEFAULT_RETRY,
        )

    # ───────────────────────── a decision step (ADR 0121) ─────────────────────────

    async def _run_decision(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, context: dict[str, Any]
    ) -> Any:
        """A decision model answers the step's questions through the project's gateway: one activity,
        no run to start or await. Its answers are the step's outputs, which `when` reads on the next
        transitions as it reads an agent's (ADR 0106); its gates and its `on_fail` apply as after a run.

        A failed decision keeps the outputs the step read: its next attempt is asked about the same
        state. A refusal of the configuration escalates the work item, as `prepare_stage`'s does."""
        actor = engine.decision_of(transition)
        assert actor is not None, "a decision step without its decision actor"
        key = transition.key
        attempt = self.attempts[key]
        self.attempts[key] = attempt + 1
        try:
            decided = await self._call(
                decision_activities.decide,
                decision_activities.decision_request(
                    project_id=params.project_id,
                    work_item_id=params.work_item_id,
                    transition=transition,
                    decision=actor,
                    attempt=attempt + 1,
                    last_outputs=self.last_outputs,
                ),
                start_to_close_timeout=timedelta(
                    seconds=actor.timeout_seconds + decision_activities.DECISION_MARGIN_S
                ),
                retry_policy=DEFAULT_RETRY,
            )
        except ActivityError as error:
            escalated = await self._configuration_refused(params, engine, transition, error)
            if escalated is None:
                raise
            return escalated
        run_id = str(decided["run_id"])
        result = StageResult.model_validate(decided["result"], context=STORED_DOCUMENT)
        self.cost_usd = float(decided["ticket_cost_usd"])  # the ledger, as after a run
        self.last_run = run_id
        if result.status is StageStatus.DONE:
            self.last_outputs = result.outputs.model_dump(mode="json", exclude_none=True) or None
            self.last_stage = key
        outcomes = await self._gates(params, transition, run_id)
        decision = engine.after_stage(
            transition,
            result,
            self._counted_attempts(key),
            outcomes,
            ceiling=_attempts_ceiling(context, actor),
        )
        decision = self._identical_failure(engine, transition, result, decision)
        if decision.escalated and decision.next_state == engine.question_state():
            await self._create_request(
                params,
                transition,
                kind="approval",
                payload={
                    "question": f"The decision `{key}` did not decide: {result.summary}",
                    "options": [],
                    "summary": result.summary,
                    "run_id": run_id,
                    "reason": result.reason or "decision",
                },
            )
        return decision

    def _identical_failure(self, engine: WorkflowEngine, transition: Any, result: Any, decision: Any) -> Any:
        """A retry of a stage that failed exactly like its previous attempt escalates (S27-07)."""
        from tranibor_core.dsl.engine import failure_signature

        signature = failure_signature(result)
        previous = self.failure_signatures.pop(transition.key, None)
        # A success, or an escalation (a person takes over; a replay of the stage starts afresh):
        # nothing to compare the next attempt with.
        if signature is None or decision.escalated:
            return decision
        if decision.retried and signature == previous and workflow.patched(IDENTICAL_FAILURE_ESCALATES):
            return engine.escalate(
                transition, f"the same failure twice in a row, not retried again: {signature[:200]}"
            )
        self.failure_signatures[transition.key] = signature
        return decision
