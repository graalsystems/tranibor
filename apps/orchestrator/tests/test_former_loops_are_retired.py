"""A loop started under a project's former id (`reconcile-<slug>`, `mem-<slug>`) is stopped when the worker
starts its successor, unless its memo names another organisation.

A loop older than the memo names no organisation. It was left running beside the new one, and failed at every
pass when two organisations hold a project of that slug.
"""

from __future__ import annotations

import base64
import os
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from temporalio import workflow
from temporalio.client import WorkflowExecutionStatus
from temporalio.worker import Worker
from tranibor_core.temporal_connection import (
    ORG_MEMO,
    TemporalSecurity,
    data_converter,
    organisation_scope,
    parse_codec_keys,
)
from tranibor_orchestrator import train_client
from tranibor_testkit.temporal_dev import start_time_skipping_server

pytestmark = pytest.mark.asyncio

ORG = "01a0e316-ed5d-72f7-9729-ccc60d497fa2"
OTHER = "01a0e316-ed5d-72f7-9729-ccc60d497fa3"
KEYS = f"k1:{base64.b64encode(os.urandom(32)).decode()}"
RETIRE = [
    (train_client.retire_legacy_reconciliation_loop, "reconcile-personal-0a1b"),
    (train_client.retire_legacy_memory_loop, "mem-personal-0a1b"),
]


@workflow.defn(name="FormerLoop", sandboxed=False)
class FormerLoop:
    def __init__(self) -> None:
        self.stopped = False

    @workflow.signal
    def stop(self, payload: dict[str, Any]) -> None:
        self.stopped = True

    @workflow.run
    async def run(self) -> None:
        await workflow.wait_condition(lambda: self.stopped)


@pytest_asyncio.fixture(params=[KEYS, None], ids=["codec", "clear"])
async def client(request: Any, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Any]:
    security = TemporalSecurity(codec_keys=parse_codec_keys(request.param) if request.param else ())

    class _Settings:
        fakes = False

    async def connect() -> Any:
        return environment.client

    monkeypatch.setattr(train_client, "get_settings", _Settings)
    monkeypatch.setattr(train_client, "_connect", connect)
    environment = await start_time_skipping_server(data_converter=data_converter(security))
    try:
        async with Worker(environment.client, task_queue="loops", workflows=[FormerLoop]):
            yield environment.client
    finally:
        await environment.shutdown()


async def _start(client: Any, workflow_id: str, organisation: str | None) -> Any:
    memo = {ORG_MEMO: organisation} if organisation else None
    with organisation_scope(organisation):
        return await client.start_workflow("FormerLoop", id=workflow_id, task_queue="loops", memo=memo)


@pytest.mark.parametrize(("retire", "workflow_id"), RETIRE)
@pytest.mark.parametrize("owner", [None, ORG])
async def test_a_former_loop_is_stopped(
    client: Any, owner: str | None, retire: Any, workflow_id: str
) -> None:
    handle = await _start(client, workflow_id, owner)
    with organisation_scope(ORG):
        assert await retire("personal-0a1b", ORG)
    await handle.result()
    with organisation_scope(ORG):
        assert not await retire("personal-0a1b", ORG)  # it runs no more: nothing to stop


@pytest.mark.parametrize("client", [KEYS], ids=["codec"], indirect=True)
@pytest.mark.parametrize(("retire", "workflow_id"), RETIRE)
async def test_the_loop_of_another_organisation_is_left_alone(
    client: Any, retire: Any, workflow_id: str
) -> None:
    handle = await _start(client, workflow_id, OTHER)
    with organisation_scope(ORG):
        assert not await retire("personal-0a1b", ORG)
    assert (await handle.describe()).status is WorkflowExecutionStatus.RUNNING
    await handle.terminate()
