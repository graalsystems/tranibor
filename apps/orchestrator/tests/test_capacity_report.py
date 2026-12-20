"""The executor's worker keeps its capacity report where the console reads it (ADR 0340).

A report is information: one that fails is logged and tried again at the next turn, never a worker stopped.
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_contracts import ExecutorKind
from tranibor_core.runner_capacity import RunnerCapacity


class _Describing:
    kind = ExecutorKind.AGENT_SANDBOX

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def describe_capacity(self, namespace: str) -> RunnerCapacity:
        self.asked.append(namespace)
        return RunnerCapacity(executor="agent_sandbox", namespace=namespace, max_active=20)


class _Silent:
    kind = ExecutorKind.ACA


class _Broken(_Describing):
    async def describe_capacity(self, namespace: str) -> RunnerCapacity:
        raise RuntimeError("apiserver down")


async def _stored() -> dict[str, Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import RunnerCapacityReport
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(RunnerCapacityReport))).scalars().all()
        return {row.executor: dict(row.report) for row in rows}


async def test_a_report_is_written_and_replaced(setup: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_orchestrator.capacity_report import report_once

    monkeypatch.setenv("HOSTNAME", "tranibor-executor-0")
    executor = _Describing()
    first = await report_once(executor)
    assert first is not None and first.max_active == 20
    await report_once(executor)
    stored = await _stored()
    assert list(stored) == ["agent_sandbox"]
    assert stored["agent_sandbox"]["max_active"] == 20
    assert stored["agent_sandbox"]["reported_by"] == "tranibor-executor-0"
    assert stored["agent_sandbox"]["reported_at"]
    assert len(executor.asked) == 2


async def test_an_executor_that_does_not_describe_itself_is_said_so(setup: Any) -> None:
    from tranibor_orchestrator.capacity_report import report_once

    report = await report_once(_Silent())
    assert report is not None
    assert report.gaps == ["the aca executor does not describe its capacity"]
    assert (await _stored())["aca"]["gaps"] == report.gaps


async def test_a_failed_report_writes_nothing_and_raises_nothing(setup: Any) -> None:
    from tranibor_orchestrator.capacity_report import report_once

    assert await report_once(_Broken()) is None
    assert await _stored() == {}


async def _queues_that_report(monkeypatch: pytest.MonkeyPatch, queues: list[str]) -> bool:
    """Run `run_worker` with `queues` until it waits forever, and say whether it started the reports."""
    import asyncio

    import temporalio.worker
    import tranibor_adapters
    from temporalio.client import Client
    from tranibor_orchestrator import capacity_report, worker

    started = asyncio.Event()

    async def connect(*_: object, **__: object) -> object:
        return object()

    class _Worker:
        def __init__(self, client: object, **keywords: Any) -> None:
            pass

        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *_: object) -> None:
            return None

    async def report_forever() -> None:
        started.set()

    monkeypatch.setattr(tranibor_adapters, "load_extensions", list)
    monkeypatch.setattr(Client, "connect", connect)
    monkeypatch.setattr(temporalio.worker, "Worker", _Worker)
    monkeypatch.setattr(capacity_report, "report_forever", report_forever)
    running = asyncio.create_task(worker.run_worker(queues))
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
    except TimeoutError:
        return False
    finally:
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
    return True


async def test_the_executor_s_worker_reports_and_no_other_does(monkeypatch: pytest.MonkeyPatch) -> None:
    assert await _queues_that_report(monkeypatch, ["executor"]) is True
    assert await _queues_that_report(monkeypatch, ["tracker"]) is False
