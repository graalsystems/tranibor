"""A real local Temporal server for the tests `FakeTemporal` cannot stand for."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any

import pytest


@pytest.fixture
async def env() -> AsyncIterator[Any]:
    from temporalio.client import Client
    from temporalio.testing import WorkflowEnvironment
    from tranibor_testkit.temporal_dev import start_local_dev_server

    address = os.environ.get("TRANIBOR_TEST_TEMPORAL_ADDRESS")
    if address:
        namespace = os.environ.get("TRANIBOR_TEST_TEMPORAL_NAMESPACE", "default")
        yield WorkflowEnvironment.from_client(await Client.connect(address, namespace=namespace))
        return
    # Started again when it is only late to answer, under a busy machine (`tranibor_testkit.temporal_dev`).
    environment = await start_local_dev_server()
    try:
        yield environment
    finally:
        await environment.shutdown()


def real_temporal(env: Any, queue: str) -> Any:
    from tranibor_api.temporal import RealTemporal

    temporal = RealTemporal("unused:7233", env.client.namespace, queue)

    async def connected() -> Any:
        return env.client

    temporal.client = connected  # type: ignore[method-assign]
    return temporal
