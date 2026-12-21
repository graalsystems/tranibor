# SPDX-License-Identifier: Apache-2.0
"""`KnowledgeAudit`: a knowledge base's pairs of passages judged, its conflict register filled (S88-09,
ADR 0246 §4-9).

plan, then, when the plan batches, one `submit_audit_batch` (its id is kept on the base, so a replay
submits nothing) and `collect_audit_batch` polled between durable timers until the batch ended; then
`judge_audit` judges what no answer is stored for, one call each, a budget check before each; then
`record_audit` checks every stored answer (both quotes in their passages) and records the conflicts.
A failure ends in `fail_audit`: the base says why, and the answers already stored stay for the next run.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

from .scheduling import execute_on_its_queue

with workflow.unsafe.imports_passed_through():
    from ..activities import knowledge as activities

RETRY = RetryPolicy(maximum_attempts=3, initial_interval=timedelta(seconds=10))
#: Judging is one call per pair, up to the audit's cap of pairs: a long activity, idempotent by digest.
JUDGE_TIMEOUT = timedelta(hours=2)
TIMEOUT = timedelta(minutes=20)
POLL_RETRY = RetryPolicy(
    maximum_attempts=8,
    initial_interval=timedelta(seconds=30),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(minutes=10),
)
#: A batch ends within 24 hours; the workflow stops waiting a little after that.
MAX_BATCH_WAIT = timedelta(hours=26)


@workflow.defn(name="KnowledgeAudit", sandboxed=False)
class KnowledgeAudit:
    def __init__(self) -> None:
        self.phase = "plan"
        self.spent = 0.0

    @workflow.query
    def status(self) -> dict[str, Any]:
        return {"phase": self.phase, "spent_usd": self.spent}

    async def _call(
        self, activity: Any, payload: dict[str, Any], retry: RetryPolicy = RETRY, limit: timedelta = TIMEOUT
    ) -> dict[str, Any]:
        result: dict[str, Any] = await execute_on_its_queue(
            activity, payload, start_to_close_timeout=limit, retry_policy=retry
        )
        return result

    async def _batch(self, base: dict[str, Any], planned: dict[str, Any]) -> None:
        sent = await self._call(activities.submit_audit_batch, base)
        if sent.get("status") != "submitted":  # nothing to do, or no batch: the synchronous path
            return
        pause = timedelta(seconds=max(int(planned.get("batch_poll_s") or 120), 1))
        waited = timedelta()
        while waited <= MAX_BATCH_WAIT:
            got = await self._call(activities.collect_audit_batch, base, POLL_RETRY)
            if got.get("status") != "in_progress":
                self.spent += float(got.get("cost_usd") or 0.0)
                return
            await workflow.sleep(pause)
            waited += pause
        raise ApplicationError("the batch did not end within 26 hours", type="AuditError", non_retryable=True)

    @workflow.run
    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        base = {"org": payload["org"], "base_id": payload["base_id"]}
        try:
            planned = await self._call(activities.plan_audit, {**base, "max_usd": payload.get("max_usd")})
            if planned.get("status") != "planned":
                return planned
            if planned.get("batch"):
                self.phase = "batch"
                await self._batch(base, planned)
            self.phase = "judge"
            judged = await self._call(
                activities.judge_audit,
                {**base, "spent_usd": self.spent, "max_usd": payload.get("max_usd")},
                limit=JUDGE_TIMEOUT,
            )
            self.spent += float(judged.get("cost_usd") or 0.0)
            self.phase = "record"
            return await self._call(
                activities.record_audit,
                {
                    **base,
                    "requested_by": payload["requested_by"],
                    "model": planned.get("model"),
                    "run": {**judged, "spent_usd": self.spent},
                },
            )
        except (ActivityError, ApplicationError) as error:
            cause = getattr(error, "cause", None) or error
            return await self._call(
                activities.fail_audit,
                {
                    **base,
                    "error": str(getattr(cause, "message", None) or cause),
                    "code": "failed",
                    "requested_by": payload["requested_by"],
                },
            )
