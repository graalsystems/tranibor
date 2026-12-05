# SPDX-License-Identifier: Apache-2.0
"""S89-53: the runner keeps the machine awake while it holds a run (ADR 0240 §10).

`caffeinate` on macOS, `systemd-inhibit` on Linux when it is there, none recorded otherwise; one inhibitor
for every run held, released when the last run ends. A machine that offers none never costs a run.
"""

from __future__ import annotations

import asyncio
import io
from collections.abc import Sequence
from pathlib import Path

from tranibor_outpost.awake import CAFFEINATE, NONE, SYSTEMD_INHIBIT, Awake, command_for

from .test_daemon_runs import runs_bench, until


class FakeChild:
    def __init__(self, argv: Sequence[str]) -> None:
        self.argv = list(argv)
        self.ended = asyncio.Event()
        self.terminated = False

    def terminate(self) -> None:
        self.terminated = True
        self.ended.set()

    def kill(self) -> None:
        self.ended.set()

    async def wait(self) -> int:
        await self.ended.wait()
        return 0


class Machine:
    """A machine's platform, its tools on the path, and the inhibitors it was asked for."""

    def __init__(self, platform: str, tools: set[str], *, fails: bool = False) -> None:
        self.platform, self.tools, self.fails = platform, tools, fails
        self.children: list[FakeChild] = []

    def which(self, name: str) -> str | None:
        return f"/usr/bin/{name}" if name in self.tools else None

    async def spawn(self, argv: Sequence[str]) -> FakeChild:
        if self.fails:
            raise PermissionError("not executable")
        self.children.append(FakeChild(argv))
        return self.children[-1]

    def awake(self) -> Awake:
        return Awake(platform=self.platform, which=self.which, spawn=self.spawn, pid=4242)


def test_each_platform_gets_its_own_inhibitor_and_none_otherwise() -> None:
    mac = command_for("darwin", Machine("darwin", {"caffeinate"}).which, 7)
    assert mac == (CAFFEINATE, ["caffeinate", "-i", "-w", "7"])
    linux = command_for("linux", Machine("linux", {"systemd-inhibit", "tail"}).which, 7)
    assert linux is not None and linux[0] == SYSTEMD_INHIBIT and "--pid=7" in linux[1]
    assert "--what=idle:sleep" in linux[1]
    assert command_for("linux", Machine("linux", {"tail"}).which, 7) is None
    assert command_for("darwin", Machine("darwin", set()).which, 7) is None
    assert command_for("win32", Machine("win32", {"caffeinate", "systemd-inhibit"}).which, 7) is None


async def test_one_inhibitor_is_held_for_all_runs_and_released_with_the_last() -> None:
    machine = Machine("darwin", {"caffeinate"})
    awake = machine.awake()
    assert awake.method == NONE
    await awake.acquire()
    await awake.acquire()
    assert (awake.method, awake.runs, len(machine.children)) == (CAFFEINATE, 2, 1)
    await awake.release()
    assert not machine.children[0].terminated, "a run still holds it"
    await awake.release()
    assert machine.children[0].terminated and (awake.method, awake.runs) == (NONE, 0)
    await awake.acquire()
    assert len(machine.children) == 2, "a later run holds a new one"
    await awake.release()


async def test_a_machine_with_no_inhibitor_or_one_that_will_not_start_records_none(
    daemon_log: io.StringIO,
) -> None:
    for machine in (Machine("linux", set()), Machine("darwin", {"caffeinate"}, fails=True)):
        awake = machine.awake()
        await awake.acquire()
        assert (awake.method, awake.runs) == (NONE, 1)
        await awake.release()
        assert awake.runs == 0
    assert daemon_log.getvalue().count('"awake.none"') == 2


async def test_the_lane_keeps_the_machine_awake_from_a_run_s_start_to_its_end(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    machine = Machine("linux", {"systemd-inhibit", "tail"})
    awake = machine.awake()
    b = await runs_bench(tmp_path, daemon_log)
    b.door.submit_run()
    await b.start(awake=awake)
    await until(lambda: len(b.host.started) == 1)
    run, _ = b.host.started[0]
    await until(lambda: awake.method == SYSTEMD_INHIBIT)
    assert awake.runs == 1 and len(machine.children) == 1
    b.host.finish(run.id, 0)
    await until(lambda: awake.runs == 0)
    assert machine.children[0].terminated and awake.method == NONE
    await b.stop()


async def test_a_machine_with_no_inhibitor_still_runs_its_run(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    awake = Machine("linux", set()).awake()
    b = await runs_bench(tmp_path, daemon_log)
    b.door.submit_run()
    await b.start(awake=awake)
    await until(lambda: len(b.host.started) == 1)
    run, _ = b.host.started[0]
    b.host.finish(run.id, 0)
    await until(lambda: awake.runs == 0)
    await b.stop()
    assert awake.method == NONE and b.logged("awake.none")
