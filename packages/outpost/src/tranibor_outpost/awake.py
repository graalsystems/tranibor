# SPDX-License-Identifier: Apache-2.0
"""Keeps a person's machine awake while its runner holds a run (ADR 0240 §10, S89-53).

A laptop that sleeps in the middle of a run stops the run's agent and its lease lapses. While the daemon
holds at least one run it holds one *inhibitor*, shared by every run it holds and released when the last
run ends (or the daemon stops):

- macOS: `caffeinate -i -w <daemon pid>` (no idle sleep; `-w` ends it with the daemon, even a killed one);
- Linux: `systemd-inhibit --what=idle:sleep ... tail --pid=<daemon pid> -f /dev/null` when `systemd-inhibit`
  is on the path (the `tail` ends with the daemon, even a killed one);
- anywhere else, or when the tool is missing or will not start: **none**, recorded in the daemon's log
  (`awake.none`, with the reason) and in `Awake.method`. A run is never refused, delayed or failed for it.

Nothing here touches the run, its token or its environment: the inhibitor's argv names the daemon's pid
and a fixed reason, never a run id.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import sys
from collections.abc import Callable, Sequence
from typing import Any, Final, Protocol

from .logs import get_logger

log = get_logger()

#: What the machine is told it is kept awake for.
WHY: Final = "a Tranibor run is in progress on this runner"
#: Seconds an inhibitor gets to end after `terminate` before it is killed.
STOP_WAIT_S: Final = 3.0

NONE: Final = "none"
CAFFEINATE: Final = "caffeinate"
SYSTEMD_INHIBIT: Final = "systemd-inhibit"


class Inhibitor(Protocol):
    """The part of a child process this module uses."""

    def terminate(self) -> None: ...
    def kill(self) -> None: ...
    async def wait(self) -> int: ...


async def _spawn(argv: Sequence[str]) -> Inhibitor:
    return await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )


def command_for(platform: str, which: Callable[[str], str | None], pid: int) -> tuple[str, list[str]] | None:
    """The inhibitor this machine offers: its method's name and argv, or None when it offers none."""
    if platform == "darwin" and which("caffeinate"):
        return CAFFEINATE, ["caffeinate", "-i", "-w", str(pid)]
    if platform.startswith("linux") and which("systemd-inhibit") and which("tail"):
        return SYSTEMD_INHIBIT, [
            "systemd-inhibit",
            "--what=idle:sleep",
            "--who=tranibor-outpost",
            f"--why={WHY}",
            "--mode=block",
            "tail",
            f"--pid={pid}",
            "-f",
            "/dev/null",
        ]
    return None


class Awake:
    """One inhibitor for as many runs as the daemon holds: `acquire` per run, `release` per run."""

    def __init__(
        self,
        *,
        platform: str = sys.platform,
        which: Callable[[str], str | None] = shutil.which,
        spawn: Callable[[Sequence[str]], Any] = _spawn,
        pid: int | None = None,
    ) -> None:
        self._platform = platform
        self._which = which
        self._spawn = spawn
        self._pid = os.getpid() if pid is None else pid
        self._count = 0
        self._child: Inhibitor | None = None
        self._lock = asyncio.Lock()
        #: How the machine is kept awake now: `caffeinate`, `systemd-inhibit`, or `none` (nothing held).
        self.method = NONE

    @property
    def runs(self) -> int:
        """How many runs hold it."""
        return self._count

    async def acquire(self) -> None:
        async with self._lock:
            self._count += 1
            if self._count > 1:
                return
            found = command_for(self._platform, self._which, self._pid)
            if found is None:
                log.info("awake.none", reason=f"no inhibitor on {self._platform}")
                return
            method, argv = found
            try:
                self._child = await self._spawn(argv)
            except OSError as error:  # a missing or unrunnable tool never costs a run
                log.warning("awake.none", reason=f"{method} did not start: {str(error)[:200]}")
                return
            self.method = method
            log.info("awake.held", method=method)

    async def release(self) -> None:
        async with self._lock:
            if self._count == 0:
                return
            self._count -= 1
            if self._count > 0:
                return
            child, self._child, self.method = self._child, None, NONE
            if child is None:
                return
            with contextlib.suppress(ProcessLookupError):
                child.terminate()
            try:
                await asyncio.wait_for(child.wait(), timeout=STOP_WAIT_S)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    child.kill()
                await child.wait()
            log.info("awake.released")


__all__ = ["CAFFEINATE", "NONE", "SYSTEMD_INHIBIT", "Awake", "command_for"]
