"""`KnowledgeAudit` (S88-09, ADR 0346 §9): plan, the batch when the plan says so (submitted once, polled on
timers), the synchronous judgements of what it left, the record; a failure ends in `fail_audit`. Its
history replays (`tests/replay`)."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from temporalio import activity
from temporalio.exceptions import ApplicationError

HISTORIES = Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
HISTORY = HISTORIES / "knowledge-audit-S88-09.json"
BATCH_HISTORY = HISTORIES / "knowledge-audit-batch-S88-09.json"
PAYLOAD = {"org": "northwind", "base_id": "kb-1", "requested_by": "admin@northwind.dev", "max_usd": 5}


def stubs(*, batch: bool = False, polls: int = 2, failing: bool = False) -> tuple[list[Any], list[str]]:
    calls: list[str] = []
    left = {"polls": polls}

    @activity.defn(name="plan_audit")
    async def plan_audit(payload: dict[str, Any]) -> dict[str, Any]:
        calls.append("plan")
        planned = {"status": "planned", "pairs": 3, "todo": 3, "budget_usd": 5.0, "batch": batch}
        return {**planned, "batch_poll_s": 60, "model": "m"}

    @activity.defn(name="submit_audit_batch")
    async def submit_audit_batch(payload: dict[str, Any]) -> dict[str, Any]:
        calls.append("submit")
        return {"status": "submitted", "batch_id": "b1", "resumed": False}

    @activity.defn(name="collect_audit_batch")
    async def collect_audit_batch(payload: dict[str, Any]) -> dict[str, Any]:
        calls.append("collect")
        if left["polls"]:
            left["polls"] -= 1
            return {"status": "in_progress"}
        return {"status": "done", "cost_usd": 0.5, "stored": 2}

    @activity.defn(name="judge_audit")
    async def judge_audit(payload: dict[str, Any]) -> dict[str, Any]:
        calls.append(f"judge spent={payload['spent_usd']}")
        if failing:
            raise ApplicationError("the gateway is down", type="AuditError", non_retryable=True)
        return {"status": "done", "cost_usd": 0.25, "judged": 1, "errors": []}

    @activity.defn(name="record_audit")
    async def record_audit(payload: dict[str, Any]) -> dict[str, Any]:
        calls.append(f"record spent={payload['run']['spent_usd']}")
        return {"status": "done", "conflicts": 1, "spent_usd": payload["run"]["spent_usd"]}

    @activity.defn(name="fail_audit")
    async def fail_audit(payload: dict[str, Any]) -> dict[str, Any]:
        calls.append(f"fail {payload['error']}")
        return {"status": "failed", "error": payload["error"]}

    return [plan_audit, submit_audit_batch, collect_audit_batch, judge_audit, record_audit, fail_audit], calls


async def run(**options: Any) -> tuple[dict[str, Any], list[str], Any]:
    from temporalio.worker import Worker
    from tranibor_orchestrator.workflows.knowledge_audit import KnowledgeAudit
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    activities, calls = stubs(**options)
    environment = await start_time_skipping_server()
    try:
        async with Worker(
            environment.client, task_queue="test", workflows=[KnowledgeAudit], activities=activities
        ):
            handle = await environment.client.start_workflow(
                "KnowledgeAudit",
                PAYLOAD,
                id="knowledge-audit-kb-1",
                task_queue="test",
                execution_timeout=timedelta(days=2),
            )
            result = await handle.result()
            history = await handle.fetch_history()
    finally:
        await environment.shutdown()
    return result, calls, history


async def test_the_steps_run_in_order_and_record_once() -> None:
    result, calls, _ = await run()
    assert calls == ["plan", "judge spent=0.0", "record spent=0.25"]
    assert result["conflicts"] == 1


async def test_a_batch_is_submitted_once_polled_on_timers_and_its_spend_counted() -> None:
    _, calls, _ = await run(batch=True, polls=2)
    assert calls == [
        "plan",
        "submit",
        "collect",
        "collect",
        "collect",
        "judge spent=0.5",
        "record spent=0.75",
    ]


async def test_a_failing_step_ends_in_fail_audit_and_records_nothing() -> None:
    result, calls, _ = await run(failing=True)
    assert calls[-1].startswith("fail ") and "the gateway is down" in calls[-1]
    assert not any(c.startswith("record") for c in calls)
    assert result["status"] == "failed"


async def test_the_archived_histories_replay() -> None:
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    replayer = Replayer(workflows=all_workflows())
    _, _, history = await run()
    await replayer.replay_workflow(history)
    for path in (HISTORY, BATCH_HISTORY):
        archived = json.loads(path.read_text(encoding="utf-8"))
        await replayer.replay_workflow(WorkflowHistory.from_json("knowledge-audit-kb-1", archived))


if __name__ == "__main__":  # `python -m` from the repository root: records the archived histories again
    import asyncio

    async def _record() -> None:
        _, _, history = await run()
        HISTORY.write_text(history.to_json(), encoding="utf-8")
        _, _, batched = await run(batch=True, polls=2)
        BATCH_HISTORY.write_text(batched.to_json(), encoding="utf-8")

    asyncio.run(_record())
