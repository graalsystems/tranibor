# SPDX-License-Identifier: Apache-2.0
"""A worker told to stop drains: a release no longer leaves activities to their heartbeat limit."""

from __future__ import annotations

import asyncio
import os
import signal
from datetime import timedelta
from typing import Any

from tranibor_orchestrator.config import OrchestratorSettings
from tranibor_orchestrator.worker import build_workers, drain_when_told, stop_on_signals


class _Worker:
    def __init__(self, running: list[str], name: str) -> None:
        self.running, self.name = running, name

    async def shutdown(self) -> None:
        self.running.append(self.name)
        # Ends only once every other worker was told too: one after the other would hang here.
        while len(self.running) < 3:
            await asyncio.sleep(0)


async def test_a_signal_drains_every_queue_at_once() -> None:
    stop = stop_on_signals()
    told: list[str] = []
    draining = asyncio.create_task(drain_when_told([_Worker(told, n) for n in "abc"], stop))
    await asyncio.sleep(0)
    assert not told, "nothing drains before the signal"
    os.kill(os.getpid(), signal.SIGTERM)
    await asyncio.wait_for(draining, 5)
    assert sorted(told) == ["a", "b", "c"]


async def test_a_worker_gives_its_activities_time_to_end(temporal_env: Any) -> None:
    workers = build_workers(temporal_env.client, ["executor"], OrchestratorSettings())
    assert {worker.config()["graceful_shutdown_timeout"] for worker in workers} == {timedelta(seconds=20)}
