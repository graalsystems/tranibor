"""`start_workflow_once` asks Temporal whether the id is taken before it starts anything.

A refused start is not free: Temporal writes the first history branch of the new run, then finds the id taken
and leaves that branch behind. The tracker catch-up starts every open work item every minute, so one
deployment's database had come to 220 000 orphan branches for 198 executions (2026-12-23)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from temporalio import workflow
from temporalio.worker import Worker
from tranibor_orchestrator import train_client

pytestmark = pytest.mark.asyncio

QUEUE = "orchestrator"


@workflow.defn(name="WaitsForStop", sandboxed=False)
class WaitsForStop:
    def __init__(self) -> None:
        self.asked: str | None = None

    @workflow.signal
    def stop(self, how: str) -> None:
        self.asked = how

    @workflow.run
    async def run(self, _: dict[str, Any]) -> str:
        from temporalio.exceptions import ApplicationError

        await workflow.wait_condition(lambda: self.asked is not None)
        if self.asked == "fail":
            raise ApplicationError("asked to fail", non_retryable=True)
        return "stopped"


class _Counting:
    """The test server's client, which counts the starts that reach the server."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.starts = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    async def start_workflow(self, *args: Any, **options: Any) -> Any:
        self.starts += 1
        return await self._client.start_workflow(*args, **options)


@pytest.fixture
def server(temporal_env: Any, monkeypatch: pytest.MonkeyPatch) -> _Counting:
    counting = _Counting(temporal_env.client)

    async def connect() -> Any:
        return counting

    class _Real:
        fakes = False

    monkeypatch.setattr(train_client, "_connect", connect)
    monkeypatch.setattr(train_client, "get_settings", _Real)
    return counting


def _worker(temporal_env: Any) -> Worker:
    return Worker(temporal_env.client, task_queue=QUEUE, workflows=[WaitsForStop])


async def test_a_running_workflow_is_not_started_again_and_the_server_is_not_asked_to(
    temporal_env: Any, server: _Counting
) -> None:
    name = f"interpreter-{uuid.uuid4()}"
    async with _worker(temporal_env):
        assert await train_client.start_workflow_once("WaitsForStop", name, {}) is True
        for _ in range(3):
            assert await train_client.start_workflow_once("WaitsForStop", name, {}) is False
        assert server.starts == 1, "a refused start leaves an orphan history branch: none is sent"
        await temporal_env.client.get_workflow_handle(name).signal("stop", "end")


@pytest.mark.parametrize("how", ["end", "fail"])
async def test_an_ended_work_item_is_never_started_again(
    temporal_env: Any, server: _Counting, how: str
) -> None:
    name = f"interpreter-{uuid.uuid4()}"
    async with _worker(temporal_env):
        assert await train_client.start_workflow_once("WaitsForStop", name, {}) is True
        await _end(temporal_env, name, how)
        assert await train_client.start_workflow_once("WaitsForStop", name, {}) is False
        assert server.starts == 1


@pytest.mark.parametrize(("how", "again"), [("end", False), ("fail", True)])
async def test_a_loop_starts_again_only_when_it_failed(
    temporal_env: Any, server: _Counting, how: str, again: bool
) -> None:
    name = f"reconcile-{uuid.uuid4()}"
    options = {"relancer_si_echoue": True}  # lang: fr-ok (the pinned keyword)
    async with _worker(temporal_env):
        assert await train_client.start_workflow_once("WaitsForStop", name, {}, **options) is True
        await _end(temporal_env, name, how)
        assert await train_client.start_workflow_once("WaitsForStop", name, {}, **options) is again
        if again:
            await temporal_env.client.get_workflow_handle(name).signal("stop", "end")


async def test_a_start_that_loses_the_race_is_not_told_it_started_the_run(
    temporal_env: Any, server: _Counting, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two callers find the id free at the same moment: the second one's start is refused, and says so."""
    name = f"interpreter-{uuid.uuid4()}"

    async def free(*_: Any, **__: Any) -> bool:
        return False

    async with _worker(temporal_env):
        assert await train_client.start_workflow_once("WaitsForStop", name, {}) is True
        monkeypatch.setattr(train_client, "_holds_its_id", free)
        assert await train_client.start_workflow_once("WaitsForStop", name, {}) is False
        await temporal_env.client.get_workflow_handle(name).signal("stop", "end")


async def _end(temporal_env: Any, name: str, how: str) -> None:
    from temporalio.client import WorkflowFailureError

    handle = temporal_env.client.get_workflow_handle(name)
    await handle.signal("stop", how)
    if how == "fail":
        with pytest.raises(WorkflowFailureError):
            await handle.result()
    else:
        assert await handle.result() == "stopped"
