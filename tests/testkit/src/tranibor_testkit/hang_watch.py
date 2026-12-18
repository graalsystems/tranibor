# SPDX-License-Identifier: Apache-2.0
"""A test that runs past `TRANIBOR_TEST_TIMEOUT_S` seconds is named, its process's stacks are printed, and
the process ends.

The nightly's `core-without-plugins` job ran into its 120-minute timeout at 95 % (run 47540038602): `-q`
prints a dot per test that ENDED, so the log named nothing, and the runner killed every worker without a
word. `pytest-timeout` is not a dependency; this is the part of it the suites need. With the variable set,
each test arms a timer:

- at the limit, the test's id and the stacks of every thread of its process go to the process's own
  standard error (the descriptor copied in `pytest_configure`, before any test's capture), then the
  process exits with status 1. Under pytest-xdist the controller reports "worker 'gwN' crashed while
  running '<test>'", starts another worker and goes on; the job ends red, early, with the test's name;
- then the tasks of every event loop of the process that is not closed (`asyncio.all_tasks`), each with its
  name, its coroutine and its stack: a hung async test's threads show only the loop waiting in `select`
  (#3184, a teardown that waited 40 minutes in `_cancel_all_tasks` for a task nobody named), the tasks show
  what each is awaiting;
- a test that holds the interpreter lock (a C call that never returns) does not let that timer run:
  `faulthandler.dump_traceback_later` dumps and exits `GRACE_S` later, from a thread of its own.

Unset, or `0`, nothing is armed. The root `conftest.py` registers this plugin for every suite.
"""

from __future__ import annotations

import asyncio
import faulthandler
import gc
import io
import os
import threading
from collections.abc import Generator

import pytest

ENV = "TRANIBOR_TEST_TIMEOUT_S"
#: How long after the named dump the interpreter-level dump ends a process whose main thread holds the GIL.
GRACE_S = 30.0

#: The copy of the process's standard error, taken in `pytest_configure`.
_STDERR: list[int] = []


def limit_s() -> float:
    """The limit the environment sets, 0 when there is none (unset, empty, `0` or not a number)."""
    try:
        return max(float(os.environ.get(ENV, "") or 0), 0.0)
    except ValueError:
        return 0.0


def pytest_configure(config: pytest.Config) -> None:
    if limit_s() and not _STDERR:
        # The global capture is suspended here: descriptor 2 is the process's real standard error. During a
        # test it points into the capture's temporary file, which a process that exits never prints.
        _STDERR.append(os.dup(2))


def _loops() -> list[asyncio.AbstractEventLoop]:
    """Every event loop of the process that is not closed. Another thread's running loop cannot be asked for
    (`asyncio.get_running_loop` answers for its own thread only): the collector's objects are searched,
    once, at the limit."""
    return [
        found
        for found in gc.get_objects()
        if isinstance(found, asyncio.AbstractEventLoop) and not found.is_closed()
    ]


def tasks_report() -> str:
    """The unfinished tasks of every open event loop, each with its name, its coroutine and its stack, as
    `Task.print_stack` writes it; read from the timer's thread while the loop's own is stuck."""
    out = io.StringIO()
    for loop in _loops():
        try:
            tasks = asyncio.all_tasks(loop)
        except RuntimeError as failure:  # the set changed under the read, a thousand times over
            out.write(f"\n--- {loop!r}: its tasks could not be read ({failure})\n")
            continue
        state = "running" if loop.is_running() else "not running"
        out.write(f"\n--- {len(tasks)} unfinished task(s) of {loop!r} ({state})\n")
        for task in sorted(tasks, key=lambda t: t.get_name()):
            out.write(f"\nTask {task.get_name()!r}, coroutine {task.get_coro()!r}:\n")
            try:
                task.print_stack(file=out)
            except Exception as failure:  # one task's stack must not cost the others'
                out.write(f"  (its stack could not be read: {failure!r})\n")
    return out.getvalue()


def _expired(nodeid: str, limit: float) -> None:
    stderr = _STDERR[0]
    worker = os.environ.get("PYTEST_XDIST_WORKER", "the main process")
    os.write(
        stderr,
        f"\n+++ {nodeid} is still running after {limit:.0f}s ({ENV}, {worker}); the stacks of every "
        "thread and the tasks of every event loop follow, then the process exits\n".encode(),
    )
    faulthandler.dump_traceback(file=stderr, all_threads=True)
    try:
        report = tasks_report()
    except Exception as failure:  # the exit below must happen whatever the report does
        report = f"\n--- the event loops' tasks could not be read: {failure!r}\n"
    os.write(stderr, f"\n+++ {nodeid}: the tasks of its event loops{report or ' (none)'}\n".encode())
    os.write(stderr, f"+++ {nodeid}: exiting after {limit:.0f}s\n".encode())
    os._exit(1)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(
    item: pytest.Item, nextitem: pytest.Item | None
) -> Generator[None, object, object]:
    limit = limit_s()
    if not limit or not _STDERR:
        return (yield)
    timer = threading.Timer(limit, _expired, args=(item.nodeid, limit))
    timer.daemon = True
    timer.start()
    faulthandler.dump_traceback_later(limit + GRACE_S, exit=True, file=_STDERR[0])
    try:
        return (yield)
    finally:
        timer.cancel()
        faulthandler.cancel_dump_traceback_later()
