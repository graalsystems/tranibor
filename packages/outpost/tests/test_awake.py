# SPDX-License-Identifier: Apache-2.0
"""S89-53: the runner keeps the machine awake while it holds a run (ADR 0262 §10).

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
        self.returncode: int | None = None

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = -15
        self.ended.set()

    def kill(self) -> None:
        self.returncode = -9
        self.ended.set()

    async def wait(self) -> int:
        await self.ended.wait()
        return 0


class Machine:
    """A machine's platform, its tools on the path, and the inhibitors it was asked for."""

    def __init__(
        self, platform: str, tools: set[str], *, fails: bool = False, slow: bool = False, dies: bool = False
    ) -> None:
        self.platform, self.tools, self.fails, self.slow, self.dies = platform, tools, fails, slow, dies
        self.children: list[FakeChild] = []
        self.spawning = asyncio.Event()

    def which(self, name: str) -> str | None:
        return f"/usr/bin/{name}" if name in self.tools else None

    async def spawn(self, argv: Sequence[str]) -> FakeChild:
        if self.fails:
            raise PermissionError("not executable")
        if self.slow:
            self.spawning.set()
            await asyncio.sleep(3600)
        child = FakeChild(argv)
        self.children.append(child)
        if self.dies:
            child.ended.set()
            child.returncode = 1
        return child

    def awake(self) -> Awake:
        return Awake(platform=self.platform, which=self.which, spawn=self.spawn, pid=4242, settle_s=0.01)


def test_each_platform_gets_its_own_inhibitor_and_none_otherwise() -> None:
    mac = command_for("darwin", Machine("darwin", {"caffeinate"}).which, 7)
    assert mac == (CAFFEINATE, ["caffeinate", "-i", "-w", "7"])
    linux = command_for("linux", Machine("linux", {"systemd-inhibit", "tail"}).which, 7)
    assert linux is not None and linux[0] == SYSTEMD_INHIBIT and "--pid=7" in linux[1]
    assert "--what=idle:sleep" in linux[1]
    assert command_for("linux", Machine("linux", {"tail"}).which, 7) is None
    assert command_for("linux", Machine("linux", {"systemd-inhibit"}).which, 7) is None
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


async def test_a_cancel_during_the_spawn_leaves_no_hold_and_no_child() -> None:
    machine = Machine("darwin", {"caffeinate"}, slow=True)
    awake = machine.awake()
    task = asyncio.create_task(awake.acquire())
    await machine.spawning.wait()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled() and (awake.runs, awake.method) == (0, NONE)
    machine.slow = False
    await awake.acquire()
    assert len(machine.children) == 1 and awake.method == CAFFEINATE, "a later run holds one"
    await awake.release()
    assert machine.children[0].terminated


async def test_a_cancel_while_the_inhibitor_settles_stops_it() -> None:
    machine = Machine("darwin", {"caffeinate"})
    awake = Awake(platform="darwin", which=machine.which, spawn=machine.spawn, pid=1, settle_s=3600)
    task = asyncio.create_task(awake.acquire())
    await until(lambda: len(machine.children) == 1)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert machine.children[0].terminated and (awake.runs, awake.method) == (0, NONE)


async def test_a_failed_start_is_tried_again_by_the_next_run(daemon_log: io.StringIO) -> None:
    machine = Machine("darwin", {"caffeinate"}, fails=True)
    awake = machine.awake()
    await awake.acquire()
    assert (awake.method, awake.runs) == (NONE, 1)
    machine.fails = False
    await awake.acquire()
    assert (awake.method, awake.runs, len(machine.children)) == (CAFFEINATE, 2, 1)
    await awake.release()
    assert not machine.children[0].terminated
    await awake.release()
    assert machine.children[0].terminated


async def test_an_inhibitor_that_ends_at_once_is_not_claimed(daemon_log: io.StringIO) -> None:
    machine = Machine("linux", {"systemd-inhibit", "tail"}, dies=True)
    awake = machine.awake()
    await awake.acquire()
    assert (awake.method, awake.runs) == (NONE, 1)
    assert "ended at once" in daemon_log.getvalue() and '"awake.held"' not in daemon_log.getvalue()
    await awake.release()


async def test_the_inhibitor_is_released_when_the_run_s_work_raises_is_cancelled_or_drained(
    tmp_path: Path, daemon_log: io.StringIO
) -> None:
    machine = Machine("linux", {"systemd-inhibit", "tail"})
    awake = machine.awake()
    b = await runs_bench(tmp_path, daemon_log)
    daemon = await b.start(awake=awake)
    lane = daemon.runs
    assert lane is not None

    async def raises(stop: asyncio.Event) -> None:
        raise RuntimeError("the work failed")

    async def waits(stop: asyncio.Event) -> None:
        await stop.wait()

    async def forever(stop: asyncio.Event) -> None:
        await asyncio.sleep(3600)

    lane._hold("raises", raises)
    await until(lambda: len(machine.children) == 1 and awake.runs == 0)
    assert machine.children[0].terminated, "released when the work raised"
    lane._hold("cancelled", forever)
    await until(lambda: awake.runs == 1 and len(machine.children) == 2)
    lane._held["cancelled"].cancel()
    await until(lambda: awake.runs == 0)
    assert machine.children[1].terminated, "released when the task was cancelled"
    lane._hold("drained", forever)
    await until(lambda: awake.runs == 1 and len(machine.children) == 3)
    await lane.drain()
    assert (awake.runs, awake.method) == (0, NONE) and machine.children[2].terminated
    lane._hold("stopped", waits)
    await until(lambda: awake.runs == 1 and len(machine.children) == 4)
    lane.cancel("stopped")
    await until(lambda: awake.runs == 0)
    assert machine.children[3].terminated, "released when the lane stopped the run"
    await b.stop()
