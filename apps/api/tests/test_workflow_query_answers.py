# SPDX-License-Identifier: Apache-2.0
"""A workflow's query answers None when the workflow is absent or silent (S26-01).

Asking Temporal for a workflow that does not exist raised `RPCError: workflow not found`, and the API answered
500. A workflow whose history is long to replay did the same after tens of seconds ("query task not found, or
already expired").
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from temporalio.client import WorkflowQueryFailedError
from temporalio.service import RPCError, RPCStatusCode
from tranibor_api import temporal as module
from tranibor_api.temporal import FakeTemporal, RealTemporal

WORKFLOW = "findings-billing"


async def test_the_fake_refuses_a_workflow_never_started_as_the_real_client_does() -> None:
    with pytest.raises(RPCError) as raised:
        await FakeTemporal()._query(WORKFLOW, "status_query")
    assert raised.value.status == RPCStatusCode.NOT_FOUND


async def test_the_fake_answers_a_started_workflow_without_a_scripted_answer() -> None:
    fake = FakeTemporal()
    fake.started[WORKFLOW] = {}
    assert await fake.query(WORKFLOW, "status_query") is None


class _Handle:
    def __init__(self, behaviour: Any) -> None:
        self.behaviour = behaviour

    async def query(self, name: str) -> Any:
        return await self.behaviour()


class _Client:
    def __init__(self, handle: _Handle) -> None:
        self.handle = handle

    def get_workflow_handle(self, workflow_id: str) -> _Handle:
        return self.handle


def _real(behaviour: Any) -> RealTemporal:
    temporal = RealTemporal("temporal:7233", "default", "orchestrator")
    temporal._client = _Client(_Handle(behaviour))
    return temporal


def _raise(exc: BaseException) -> Any:
    async def behaviour() -> Any:
        raise exc

    return behaviour


@pytest.mark.parametrize(
    "exc",
    [
        RPCError("workflow not found for ID: findings-billing", RPCStatusCode.NOT_FOUND, b""),
        RPCError("query task not found, or already expired", RPCStatusCode.NOT_FOUND, b""),
        RPCError("context deadline exceeded", RPCStatusCode.DEADLINE_EXCEEDED, b""),
        WorkflowQueryFailedError("unknown query type"),
    ],
)
async def test_the_real_client_answers_none_when_the_workflow_cannot_answer(exc: BaseException) -> None:
    assert await _real(_raise(exc)).query(WORKFLOW, "status_query") is None


async def test_the_real_client_does_not_wait_for_a_silent_workflow(monkeypatch: pytest.MonkeyPatch) -> None:
    async def silent() -> Any:
        await asyncio.sleep(10)

    monkeypatch.setattr(module, "QUERY_TIMEOUT_S", 0.01)
    assert await asyncio.wait_for(_real(silent).query(WORKFLOW, "status_query"), 1.0) is None


async def test_the_real_client_still_raises_what_is_not_an_absence() -> None:
    refused = RPCError("permission denied", RPCStatusCode.PERMISSION_DENIED, b"")
    with pytest.raises(RPCError):
        await _real(_raise(refused)).query(WORKFLOW, "status_query")


async def test_the_real_client_returns_the_answer() -> None:
    async def answer() -> Any:
        return {"status": "collecting"}

    assert await _real(answer).query(WORKFLOW, "status_query") == {"status": "collecting"}
