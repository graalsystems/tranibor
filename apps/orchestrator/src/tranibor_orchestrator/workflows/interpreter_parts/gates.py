# SPDX-License-Identifier: Apache-2.0
"""The guarantees of a transition, and the events they wait for.

Methods moved as they were from `workflows/interpreter.py`; the handlers stay on the class."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any

from temporalio import workflow

from ..scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_contracts import StageResult, StageStatus
    from tranibor_core import WorkflowEngine
    from tranibor_core.gates import ASKS_A_PERSON
    from tranibor_core.run_journal import NO_CHECKS_MARK, UNRUN_TESTS_PARTIAL

    from ...activities import gates as gate_activities

from ..interpreter import GATES_REREAD_AFTER_WAIT
from .base import InterpreterBase
from .helpers import DEFAULT_RETRY, InterpreterInput, wait_signal

#: A step that ends `done` with `tests_not_run`, in a workflow that holds `ci_green` somewhere, waits for the
#: CI of its pull request before its verdict counts (ADR 0312, amendment of S99-05). Before this marker the
#: verdict counted at once. Asked only for such a step. Here: `interpreter.py` is at its line cap.
CI_COMPLETES_UNRUN_TESTS = "ci-completes-unrun-tests"
#: How long that wait lasts when no `ci_green` transition declares a `timeout_hours`, and how long it looks
#: for a first check of the project's CI before it takes the project to have none.
UNRUN_TESTS_CI_HOURS = 24
NO_CHECK_HOURS = 1
#: A transition that waits for `ci_green` on a pull request with no check of the project's CI asks a person
#: after `NO_CHECK_HOURS` (ADR 0171, amendment of 2026-12-24): no agent can add a CI. Before this marker it
#: waited its whole `timeout_hours`, then followed `on_fail`. Asked only once that hour has passed.
NO_PROJECT_CI_ASKS = "no-project-ci-asks-a-person"


class GatesMixin(InterpreterBase):
    """The guarantees of a transition, and the events they wait for."""

    async def _gates(self, params: InterpreterInput, transition: Any, run_id: str) -> list[Any]:
        if not transition.gates:
            return []
        outcomes = await self._evaluate_all_gates(params, transition, run_id)
        pending = [o for o in outcomes if o.pending]
        if pending and transition.timeout_hours:
            resolved = await self._await_async_gates(params, transition, run_id, [o.name for o in pending])
            # Replaced by name: the wait returns the pending guarantees only, or all of them once
            # they are read again (`GATES_REREAD_AFTER_WAIT`).
            fresh = {o.name for o in resolved}
            outcomes = [o for o in outcomes if o.name not in fresh] + resolved
        return outcomes

    async def _evaluate_all_gates(self, params: InterpreterInput, transition: Any, run_id: str) -> list[Any]:
        """Every guarantee of the transition, read now — on entry, and again once the pending ones
        have their verdict: a synchronous one may have changed meanwhile (#359)."""
        from tranibor_core import GateOutcome

        raw = await execute_on_its_queue(
            gate_activities.evaluate_gates,
            {
                "project_id": params.project_id,
                "work_item_id": params.work_item_id,
                "run_id": run_id,
                # What the transition declares it produces: the generic `outputs_present`
                # guarantee uses it when it has no explicit list.
                "expected_outputs": list(transition.outputs),
                "gates": [{"name": g.name, "params": g.params} for g in transition.gates],
            },
            start_to_close_timeout=timedelta(minutes=3),
            retry_policy=DEFAULT_RETRY,
        )
        return [
            GateOutcome(
                name=item["name"],
                passed=item["passed"],
                pending=item["pending"],
                detail=item["detail"],
                annotations=list(item.get("annotations", [])),
            )
            for item in raw
        ]

    async def _await_async_gates(
        self, params: InterpreterInput, transition: Any, run_id: str, names: list[str]
    ) -> list[Any]:
        """Wait for the external events (CI, review) then re-evaluate, until the timeout."""
        from tranibor_core import GateOutcome

        deadline = timedelta(hours=transition.timeout_hours or 24)
        waited = timedelta()
        step = timedelta(minutes=5)
        started = workflow.now()
        while waited < deadline:
            received = await wait_signal(lambda: bool(self.inbox) or self.stopped, step)
            while self.inbox:
                event = self.inbox.popleft()
                self._absorb(event)
            raw = await execute_on_its_queue(
                gate_activities.evaluate_gates,
                {
                    "project_id": params.project_id,
                    "work_item_id": params.work_item_id,
                    "run_id": run_id,
                    "expected_outputs": list(transition.outputs),
                    "gates": [
                        {"name": g.name, "params": g.params} for g in transition.gates if g.name in names
                    ],
                },
                start_to_close_timeout=timedelta(minutes=3),
                retry_policy=DEFAULT_RETRY,
            )
            outcomes = [
                GateOutcome(
                    name=item["name"], passed=item["passed"], pending=item["pending"], detail=item["detail"]
                )
                for item in raw
            ]
            unchecked = {
                item["name"]
                for item in raw
                if item["pending"] and NO_CHECKS_MARK in item.get("annotations", [])
            }
            if (
                unchecked
                and not self.stopped
                and workflow.now() - started >= timedelta(hours=NO_CHECK_HOURS)
                and workflow.patched(NO_PROJECT_CI_ASKS)
            ):
                return [
                    replace(o, pending=False, annotations=[ASKS_A_PERSON]) if o.name in unchecked else o
                    for o in outcomes
                ]
            if not any(o.pending for o in outcomes) or self.stopped:
                # The condition first, `patched` next: an old history replayed here answers no
                # without the marker being asked any earlier (S22-32).
                if not self.stopped and workflow.patched(GATES_REREAD_AFTER_WAIT):
                    complete = await self._evaluate_all_gates(params, transition, run_id)
                    again = [o.name for o in complete if o.pending]
                    if not again:
                        return complete
                    # A guarantee pending again (CI re-run on a new push): wait for it as before.
                    names = again
                else:
                    return outcomes
            waited += step
            if received is False:  # wait_condition expired with no signal
                continue
        return [GateOutcome(name=name, passed=False, detail="timed out") for name in names]

    async def _ci_for_unrun_tests(
        self,
        params: InterpreterInput,
        engine: WorkflowEngine,
        transition: Any,
        result: StageResult,
        run_id: str,
        outcomes: list[Any],
    ) -> list[Any]:
        """The step's verdicts, with the CI's when the step could not run every test (ADR 0312, S99-05).

        `ci_green`, as the workflow declares it elsewhere, asked of this run: green lets the verdict count,
        red refuses it like any guarantee. A CI that cannot be read (no pull request, a merged one, no check
        within an hour, no answer within the `ci_green` transition's timeout) leaves the step's own verdicts,
        partial. A step that fails anyway, or that declares `ci_green` itself, waits for nothing more."""
        if result.status is not StageStatus.DONE or not result.evidence.value("tests_not_run"):
            return outcomes
        declared = [(t, g) for t in engine.wf.transitions for g in t.gates if g.name == "ci_green"]
        if (
            not declared
            or any(g.name == "ci_green" for g in transition.gates)
            or any(o.blocking or o.pending for o in outcomes)
            or not workflow.patched(CI_COMPLETES_UNRUN_TESTS)
        ):
            return outcomes
        bound = timedelta(hours=max(t.timeout_hours or UNRUN_TESTS_CI_HOURS for t, _ in declared))

        async def ask(**more: Any) -> Any:
            gate = declared[0][1]
            asked = gate.model_copy(update={"params": {**gate.params, "unrun_tests": True, **more}})
            step = transition.model_copy(update={"gates": [asked], "outputs": []})
            return (await self._evaluate_all_gates(params, step, run_id))[0]

        moved: list[dict[str, Any]] = []  # a person's moves wait for the next waiting state
        started = workflow.now()
        verdict = await ask()
        while verdict.pending and UNRUN_TESTS_PARTIAL not in verdict.annotations:
            waited = workflow.now() - started
            no_check = NO_CHECKS_MARK in verdict.annotations
            if self.stopped or waited >= bound or (no_check and waited >= timedelta(hours=NO_CHECK_HOURS)):
                verdict = await ask(give_up=True)
                break
            await wait_signal(lambda: bool(self.inbox) or self.stopped, timedelta(minutes=5))
            while self.inbox:
                event = self.inbox.popleft()
                if event.get("type") == "tracker.item.moved":
                    moved.append(event)
                else:
                    self._absorb(event)
            verdict = await ask()
        self.inbox.extend(moved)
        return outcomes if verdict.pending else [*outcomes, verdict]

    def _absorb(self, event: dict[str, Any]) -> None:
        """Translate an incoming event into `last_outcome` for the next selection."""
        kind = event.get("type", "")
        if (
            kind in {"ci.run.failed", "scm.check.completed"}
            and event.get("payload", {}).get("conclusion") == "failure"
        ):
            self.last_outcome = "ci_failed"
        elif (
            kind == "scm.pr.review_submitted" and event.get("payload", {}).get("state") == "changes_requested"
        ):
            self.last_outcome = "changes_requested"
        elif kind == "scm.pr.merged":
            self.last_outcome = "merged"
