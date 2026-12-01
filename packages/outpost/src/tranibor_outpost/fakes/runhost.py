# SPDX-License-Identifier: Apache-2.0
"""A scriptable host of a person's runs (ADR 0005): it stands for Docker wherever the daemon's runs lane is
tested without one, and outlives the daemon as containers do, so that a restart meets the runs it left.

A test scripts it: `gate` (a start that waits until the event is set, or forever), `on_start` (what to look
at when a start begins: the journal, for one), `fail_start` (a start that fails), `finish` (a run that ends
with an exit code), `forget` (a container removed behind the daemon's back), `unavailable` (a Docker that
does not answer). And reads it: `attempts` (every start asked for), `started` (each run started, with the
environment it was given), `stop_attempts` (every stop asked for, answered or not), `stopped` (each stop that
Docker carried out).

A Docker that does not answer takes a turn of the event loop before it says so, as a `docker` process does:
a caller that asked again at once would spin, and a test sees it count, not freeze.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping

from tranibor_contracts.outpost import OutpostRun, RunnerMode

from ..runs import STOPPED_EXIT, HostState, HostUnavailableError


class FakeRunHost:
    def __init__(self, mode: RunnerMode = "docker") -> None:
        self._mode: RunnerMode = mode
        self.attempts: list[str] = []
        self.started: list[tuple[OutpostRun, dict[str, str]]] = []
        self.stop_attempts: list[str] = []
        self.stopped: list[str] = []
        #: The runs it holds: None while one runs, its exit code once it ended.
        self.containers: dict[str, int | None] = {}
        self.gate: asyncio.Event | None = None
        self.on_start: Callable[[OutpostRun], None] | None = None
        self.fail_start: str | None = None
        self.unavailable = False

    @property
    def mode(self) -> RunnerMode:
        return self._mode

    async def start(self, run: OutpostRun, environment: Mapping[str, str]) -> None:
        self.attempts.append(run.id)
        if self.on_start is not None:
            self.on_start(run)
        if self.gate is not None:
            await self.gate.wait()
        if self.fail_start is not None:
            raise RuntimeError(self.fail_start)
        if run.id in self.containers:
            return  # one that exists is not started again, as a container of that name
        self.containers[run.id] = None
        self.started.append((run, dict(environment)))

    async def state(self, run_id: str) -> HostState:
        if self.unavailable:
            await asyncio.sleep(0)
            raise HostUnavailableError("Cannot connect to the Docker daemon")
        if run_id not in self.containers:
            return HostState()
        code = self.containers[run_id]
        return HostState(running=True) if code is None else HostState(exit_code=code)

    async def stop(self, run_id: str) -> int:
        self.stop_attempts.append(run_id)
        if self.unavailable:
            await asyncio.sleep(0)
            raise HostUnavailableError("Cannot connect to the Docker daemon")
        self.stopped.append(run_id)
        code = self.containers.pop(run_id, None)
        return code if code is not None else STOPPED_EXIT

    def finish(self, run_id: str, exit_code: int) -> None:
        """The run ends by itself, with this exit code."""
        self.containers[run_id] = exit_code

    def forget(self, run_id: str) -> None:
        """Its container is removed behind the daemon's back."""
        self.containers.pop(run_id, None)
