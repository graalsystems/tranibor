# SPDX-License-Identifier: Apache-2.0
"""A step parked on the actions its run proposed (S90-11, ADR 0251 §3).

A step that ends `needs_human` may name, in `awaits_actions`, actions its run proposed through a tool.
Its question then waits for them rather than for a person: each settlement wakes the work item
(`action_settled`), and once every one has settled the platform answers the question with their
outcomes, so the resumed step reads what became of them. A person may still answer first; after
`AWAIT_ACTIONS_FOR` without every settlement, the question is left to a person."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from temporalio import workflow

from ..scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from tranibor_contracts import StageResult
    from tranibor_core import Decision, WorkflowEngine

    from ...activities import actions as action_activities

from ..interpreter import AWAITS_PROPOSED_ACTIONS
from .base import InterpreterBase
from .helpers import ACTION_REREAD, DEFAULT_RETRY, InterpreterInput

#: How long a parked step waits for its actions before the question is a person's alone.
AWAIT_ACTIONS_FOR = timedelta(hours=24)
#: The statuses an action does not leave without a person: an outcome the step can read.
SETTLED = frozenset({"succeeded", "failed", "rejected", "in_doubt"})


class AwaitingMixin(InterpreterBase):
    """A step parked on the actions its run proposed (S90-11)."""

    async def _read_awaited(self, run_id: str, action_ids: list[str]) -> dict[str, Any]:
        read: dict[str, Any] = await execute_on_its_queue(
            action_activities.awaited_actions_of_run,
            {"run_id": run_id, "action_ids": action_ids},
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=DEFAULT_RETRY,
        )
        return read

    async def _ask_the_person(
        self, params: InterpreterInput, transition: Any, result: StageResult, run_id: str
    ) -> None:
        """A step that ended `needs_human`: its question, which waits for the actions it names when its
        run proposed them, or else for a person — a question, or an approval when it asked none."""
        if await self._await_actions(params, transition, result, run_id) is not None:
            return
        await self._create_request(
            params,
            transition,
            kind="question" if result.questions else "approval",
            payload={
                "question": result.questions[0].text if result.questions else result.summary,
                "options": list(result.questions[0].options) if result.questions else [],
                "summary": result.summary,
                "run_id": run_id,
            },
        )

    async def _await_actions(
        self, params: InterpreterInput, transition: Any, result: StageResult, run_id: str
    ) -> dict[str, Any] | None:
        """The question of a step that waits for its actions: asked, and `self.awaited` set. None — and
        the question is asked as before — when the step names none its run proposed through a tool."""
        # The condition first, `patched` next: a history whose steps await nothing never asks.
        if not (result.awaits_actions and workflow.patched(AWAITS_PROPOSED_ACTIONS)):
            return None
        read = await self._read_awaited(run_id, list(result.awaits_actions))
        if not read["statuses"]:
            return None
        named = list(read["statuses"])
        request = await self._create_request(
            params,
            transition,
            kind="question",
            payload={
                "question": result.questions[0].text if result.questions else result.summary,
                "options": list(result.questions[0].options) if result.questions else [],
                "summary": result.summary,
                "run_id": run_id,
                "awaits_actions": named,
            },
        )
        # Read again now the request names them: a settlement in between woke nobody.
        again = await self._read_awaited(run_id, named)
        self.awaited = {
            "request_id": str(request["request_id"]),
            "run_id": run_id,
            "statuses": dict(again["statuses"]),
            "deadline": (workflow.now() + AWAIT_ACTIONS_FOR).isoformat(),
            "reread_at": (workflow.now() + ACTION_REREAD).isoformat(),
        }
        return request

    def _awaited_status(self, action_id: str) -> str:
        assert self.awaited is not None
        return self.settled_actions.get(action_id) or str(self.awaited["statuses"].get(action_id, ""))

    def _awaited_settled(self) -> bool:
        """Every action the parked step waits for has settled."""
        if self.awaited is None:
            return False
        return all(self._awaited_status(action_id) in SETTLED for action_id in self.awaited["statuses"])

    def _awaited_wait(self, left: timedelta | None) -> timedelta | None:
        """How long to wait before looking again: the suspension's bound, the deadline or the next
        re-read, whichever comes first. `left` unchanged when nothing is awaited."""
        if self.awaited is None:
            return left
        now = workflow.now()
        bounds = [
            max(datetime.fromisoformat(str(self.awaited[at])) - now, timedelta(0))
            for at in ("deadline", "reread_at")
        ]
        return min(bounds if left is None else [*bounds, left])

    async def _awaited_timed_out(self) -> None:
        """The wait of a waiting state expired: a suspension past its bound is released, and the actions
        are looked at again."""
        left = self._suspension_left()
        if left is not None and left <= timedelta(0):
            await self._release_suspension()
        await self._look_again_at_awaited()

    async def _look_again_at_awaited(self) -> None:
        """Past the deadline, the question is a person's alone; at each `ACTION_REREAD`, the actions are
        read again, in case a settlement was not signalled."""
        if self.awaited is None:
            return
        now = workflow.now()
        if now >= datetime.fromisoformat(str(self.awaited["deadline"])):
            self.awaited = None
            return
        if now < datetime.fromisoformat(str(self.awaited["reread_at"])):
            return
        read = await self._read_awaited(str(self.awaited["run_id"]), list(self.awaited["statuses"]))
        self.awaited["statuses"].update(read["statuses"])
        self.awaited["reread_at"] = (now + ACTION_REREAD).isoformat()

    async def _answer_awaited(self, engine: WorkflowEngine) -> Decision | None:
        """Every action settled: the platform answers the question with their outcomes, and the step
        resumes — the resumed run reads the answer as a person's. None while one has not settled, or
        when the work item left that question another way."""
        if not self._awaited_settled():
            return None
        if not self._is_parked():
            self.awaited = None
            return None
        assert self.awaited is not None
        awaited = self.awaited
        read = await self._read_awaited(str(awaited["run_id"]), list(awaited["statuses"]))
        for action_id in awaited["statuses"]:
            self.settled_actions.pop(action_id, None)
        if self.suspension is not None:
            self.suspension["answered"] = True
        request_id = str(awaited["request_id"])
        return await self._resume(
            "the actions it waited for settled",
            request_id,
            {
                "request_id": request_id,
                "kind": "question",
                "approved": True,
                "answer": read["answer"],
                "decided_by": "the platform",
            },
            self.pending_request,  # the abandon offered beside the question, now moot
            engine=engine,
        )
