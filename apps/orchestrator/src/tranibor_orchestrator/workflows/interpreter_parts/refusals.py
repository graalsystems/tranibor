# SPDX-License-Identifier: Apache-2.0
"""A typed refusal of an activity escalates the work item.

Methods moved as they were from `workflows/interpreter.py`; the handlers stay on the class."""

from __future__ import annotations

from typing import Any

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from tranibor_core import WorkflowEngine
    from tranibor_core.step_effects import HEAD_MOVED, MERGE_UNPINNED, NO_BRANCH, PARTIALLY_MERGED

    from ...activities.execution import START_REFUSED
    from ...activities.interpretation import (
        message_of,
    )

from ..interpreter import (
    CHANGE_SET_MERGE,
    OPEN_PR_WITHOUT_BRANCH_ESCALATES,
    STAGE_CONFIG_REFUSAL_ESCALATES,
    START_REFUSAL_ESCALATES,
)
from .base import InterpreterBase
from .helpers import CONFIGURATION_REFUSALS, InterpreterInput, Refusal

#: `enqueue_merge` refused a work item's merge on a typed, non-retryable `HeadMoved` (the pull request's head
#: is not the judged commit) or `MergeUnpinned` (no commit can be named), nothing merged (ADR 0171,
#: ADR TRANIBOR-11): the work item escalates instead of failing the interpreter. Asked only when one of them
#: is raised and the escalation lands elsewhere than the transition's `from`: no history before it holds such
#: a failure. It lives here, not in `interpreter.py`, which is at its line cap.
MERGE_REFUSAL_ESCALATES = "merge-refusal-escalates"

#: The typed refusals of `enqueue_merge` that escalate the work item with nothing merged (ADR TRANIBOR-11), by
#: wire type, and the `reason` of the request each opens.
MERGE_REFUSALS: dict[str, str] = {HEAD_MOVED: "head_moved", MERGE_UNPINNED: "merge_unpinned"}


def merge_refusal(transition: Any, error: ActivityError) -> Refusal | None:
    """`enqueue_merge` refused the merge and merged nothing (ADR 0171, ADR TRANIBOR-11): the pull request's
    head is not the commit the gates judged, or no commit can be named. The work item escalates with the
    refusal's message; a person replays the stage, whose gates judge the head as it stands. `None` for
    any other error, which fails the interpreter as before."""
    cause = error.cause
    kind = MERGE_REFUSALS.get(cause.type or "") if isinstance(cause, ApplicationError) else None
    if not isinstance(cause, ApplicationError) or kind is None:
        return None
    detail = message_of(error)
    return Refusal(
        types=frozenset({str(cause.type)}),
        marker=MERGE_REFUSAL_ESCALATES,
        reason=detail,
        question=f"`{transition.key}` did not merge: {detail}. Replay the stage (or approve this "
        "request) so the gates judge the head as it stands.",
        kind=kind,
    )


class RefusalsMixin(InterpreterBase):
    """A typed refusal of an activity escalates the work item."""

    async def _refused(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, reason: str, detail: str
    ) -> Any:
        """The stage did not start (ADR 0047) — too little budget left, or the work item ran every
        stage the policy allows: no key, no run, a person decides."""
        if reason == "max_stages":
            decision = engine.after_stage_cap(transition, detail[:200])
        else:
            decision = engine.after_budget_exceeded(transition, detail[:200])
        if decision.next_state == engine.question_state():
            await self._create_request(
                params,
                transition,
                kind="approval",
                payload={"question": detail, "options": [], "summary": detail, "reason": reason},
            )
        return decision

    async def _configuration_refused(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, error: ActivityError
    ) -> Any:
        """`prepare_stage` refused the stage on its configuration (#543): the work item escalates,
        as after a failed attempt, with the refusal as its reason, and waits for an operator to fix
        the configuration and replay the stage. `None` — the interpreter fails, as before — for any
        other error, for a history recorded before the marker, and for a transition with nowhere
        to escalate to: going back to the state it started from would refuse again, forever."""
        detail = message_of(error)
        return await self._refusal_escalates(
            params,
            engine,
            transition,
            error,
            Refusal(
                types=CONFIGURATION_REFUSALS,
                marker=STAGE_CONFIG_REFUSAL_ESCALATES,
                reason=f"configuration refused: {detail}",
                question=f"The stage `{transition.key}` cannot start: {detail}. "
                "Fix the configuration, then replay the stage.",
                kind="configuration",
            ),
        )

    async def _start_refused(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, error: ActivityError
    ) -> Any:
        """The executor refused the run on the deployment's configuration (#750, S38-13e): the run is
        closed `failed` with the reason, and the work item escalates at once with it — another attempt
        would be refused the same way. Any other error of `start_run` is `None`, and fails the
        interpreter as before."""
        detail = message_of(error)
        return await self._refusal_escalates(
            params,
            engine,
            transition,
            error,
            Refusal(
                types=frozenset({START_REFUSED}),
                marker=START_REFUSAL_ESCALATES,
                reason=f"the executor refused the run: {detail}",
                question=f"The stage `{transition.key}` could not start: {detail}. "
                "Fix the deployment or the policy, then replay the stage.",
                kind="configuration",
            ),
        )

    async def _no_branch_refused(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, error: ActivityError
    ) -> Any:
        """`open_pull_request` found no branch to open a pull request from (S22-46, #539): the
        implementation changed nothing. The work item escalates with that reason, instead of the
        interpreter failing on GitHub's 422. Any other error — a 403, a 5xx once its retries are
        spent — is `None`, and fails the interpreter as before."""
        detail = message_of(error)
        return await self._refusal_escalates(
            params,
            engine,
            transition,
            error,
            Refusal(
                types=frozenset({NO_BRANCH}),
                marker=OPEN_PR_WITHOUT_BRANCH_ESCALATES,
                reason=detail,
                question=f"`{transition.key}` cannot open a pull request: {detail}. "
                "Check the work item (already fixed?), then close it or replay the implementation.",
                kind="no_branch",
            ),
        )

    async def _partially_merged(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, error: ActivityError
    ) -> Any:
        """`enqueue_merge` stopped a change of several repositories after merging some of them (ADR 0275
        §7, S58-14): a merged member is never reverted, and the work item escalates with the message that
        names what merged and what did not. Any other error is `None`, and fails the interpreter as
        before; a work item of one repository never raises this one."""
        detail = message_of(error)
        return await self._refusal_escalates(
            params,
            engine,
            transition,
            error,
            Refusal(
                types=frozenset({PARTIALLY_MERGED}),
                marker=CHANGE_SET_MERGE,
                reason=detail,
                question=f"`{transition.key}` merged part of the change: {detail}",
                kind="partially_merged",
            ),
        )

    async def _refusal_escalates(
        self,
        params: InterpreterInput,
        engine: WorkflowEngine,
        transition: Any,
        error: ActivityError,
        refusal: Refusal,
    ) -> Any:
        """A typed, non-retryable refusal escalates the work item, as after a failed attempt, with
        its reason; a request asks its question when it lands on the question state. `None` for any
        other error, for a history recorded before its marker, and for a transition with nowhere to
        escalate to: going back to the state it started from would refuse again, forever."""
        cause = error.cause
        if not (isinstance(cause, ApplicationError) and cause.non_retryable and cause.type in refusal.types):
            return None
        decision = engine.escalate(transition, refusal.reason[:300])
        # The condition first, `patched` next: an older history replayed here answers no without
        # the marker being asked for an error the old code did not escalate.
        if decision.next_state == transition.from_ or not workflow.patched(refusal.marker):
            return None
        detail = message_of(error)
        if decision.next_state == engine.question_state():
            await self._create_request(
                params,
                transition,
                kind="approval",
                payload={
                    "question": refusal.question,
                    "options": [],
                    "summary": detail,
                    "reason": refusal.kind,
                },
            )
        return decision
