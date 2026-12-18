# SPDX-License-Identifier: Apache-2.0
"""Steps that start together from one state and meet in another (ADR 0330).

The steps of a group are played by the same `_run_stage` as a step alone, at the same time: each its own run,
its own attempts, gates and retries. What they would share is held here: each step's outputs and run, read
as its gates are asked; the requests a step that did not decide opened, closed as superseded; no sandbox
suspended across a question, so two questions never fight for the one suspension slot.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from temporalio import workflow

from ..scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_core import WorkflowEngine
    from tranibor_core.dsl.parallel import after_parallel, parallel_steps

    from ...activities import tracker as tracker_activities

from ..interpreter import PARALLEL_STEPS
from .base import InterpreterBase
from .helpers import DEFAULT_RETRY, InterpreterInput

#: A request a step opens that stands on its own, whichever step decides: a scope change asks about paths.
STANDS_ALONE = frozenset({"scope_change"})


@dataclass(slots=True)
class RunningGroup:
    """The steps of the group being played, and what each left that the work item holds one of."""

    keys: frozenset[str]
    #: Each step's outputs and run, as they were when its gates were asked.
    seen: dict[str, tuple[dict[str, Any] | None, str]] = field(default_factory=dict)
    #: The requests each step opened (a question, an escalation), by step.
    requests: dict[str, list[str]] = field(default_factory=dict)


class ParallelMixin(InterpreterBase):
    """Steps that start together from one state (ADR 0330)."""

    #: The group being played; `None` between groups (a class default: no `__init__` to touch).
    running_group: RunningGroup | None = None

    if TYPE_CHECKING:  # the stages' mixin defines it

        async def _run_stage(
            self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, context: dict[str, Any]
        ) -> Any: ...

    async def _run_step(
        self, params: InterpreterInput, engine: WorkflowEngine, transition: Any, context: dict[str, Any]
    ) -> tuple[Any, Any]:
        """The agent's or job's step the main loop selected, alone or with the steps it starts with:
        `(the step that decided, its decision)`. The condition first, `patched` next: a workflow that
        declares no `parallel:` asks nothing, and its history is the one it was."""
        steps = parallel_steps(engine.wf, transition)
        if steps is None or not workflow.patched(PARALLEL_STEPS):
            return transition, await self._run_stage(params, engine, transition, context)
        group, members = steps
        before = self.last_outputs
        running = RunningGroup(keys=frozenset(t.key for t in members))
        self.running_group = running
        try:
            decisions = await asyncio.gather(
                *(self._run_stage(params, engine, member, context) for member in members)
            )
        finally:
            self.running_group = None
        if any(decision is None for decision in decisions):
            return transition, None  # the work item was stopped meanwhile: the main loop ends it
        decided, decision = after_parallel(group, list(zip(members, decisions, strict=True)))
        self._keep_what_the_steps_left(members, running, decided, decision.accepted, before)
        await self._close_superseded(running, decided)
        return decided, decision

    def _keep_what_the_steps_left(
        self,
        members: list[Any],
        running: RunningGroup,
        decided: Any,
        joined: bool,
        before: dict[str, Any] | None,
    ) -> None:
        """The outputs the next selection reads: every step's, in the group's order (the validator keeps their
        names apart), or those that chose the group when no step produced any. The run a `system` step reads
        next: the last step's at the join, the deciding step's otherwise."""
        merged: dict[str, Any] = {}
        for member in members:
            outputs, _ = running.seen.get(member.key, (None, ""))
            merged.update(outputs or {})
        self.last_outputs = merged or before
        seen = running.seen.get(members[-1].key if joined else decided.key)
        if seen is not None:
            self.last_run = seen[1]

    async def _close_superseded(self, running: RunningGroup, decided: Any) -> None:
        """The requests the steps that did not decide opened: the work item follows one step, the others'
        questions would wait for an answer nobody reads. A scope change stands on its own."""
        superseded = [
            request_id for key, ids in running.requests.items() if key != decided.key for request_id in ids
        ]
        for request_id in superseded:
            await execute_on_its_queue(
                tracker_activities.close_human_request,
                {
                    "request_id": request_id,
                    "decided_by": "the platform",
                    "decision": {"approved": False, "superseded": f"the work item follows `{decided.key}`"},
                },
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=DEFAULT_RETRY,
            )
        if self.awaited is not None and str(self.awaited.get("request_id")) in superseded:
            self.awaited = None

    # ───────────────────── what a step of a group would share ─────────────────────

    async def _gates(self, params: InterpreterInput, transition: Any, run_id: str) -> list[Any]:
        """A step's gates, asked right after `_run_stage` wrote its run's outputs: read here, before another
        step of the group writes its own."""
        running = self.running_group
        if running is not None and transition.key in running.keys:
            running.seen[transition.key] = (self.last_outputs, run_id)
        return await super()._gates(params, transition, run_id)

    async def _create_request(
        self,
        params: InterpreterInput,
        transition: Any,
        *,
        kind: str,
        payload: dict[str, Any],
        sla_hours: int = 24,
    ) -> dict[str, Any]:
        created: dict[str, Any] = await super()._create_request(
            params, transition, kind=kind, payload=payload, sla_hours=sla_hours
        )
        running = self.running_group
        if running is not None and transition.key in running.keys and kind not in STANDS_ALONE:
            running.requests.setdefault(transition.key, []).append(str(created["request_id"]))
        return created

    async def _suspend(self, params: InterpreterInput, run_id: str, key: str) -> None:
        """A step of a group that asks a question is not suspended: the one suspension slot is the work
        item's, and the answer replays the group, as for an executor that cannot suspend."""
        running = self.running_group
        if running is not None and key in running.keys:
            return
        await super()._suspend(params, run_id, key)
