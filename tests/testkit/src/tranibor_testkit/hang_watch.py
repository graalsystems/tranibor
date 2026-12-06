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
- a test that holds the interpreter lock (a C call that never returns) does not let that timer run:
  `faulthandler.dump_traceback_later` dumps and exits `GRACE_S` later, from a thread of its own.

Unset, or `0`, nothing is armed. The root `conftest.py` registers this plugin for every suite.
"""

from __future__ import annotations

import faulthandler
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


def _expired(nodeid: str, limit: float) -> None:
    stderr = _STDERR[0]
    worker = os.environ.get("PYTEST_XDIST_WORKER", "the main process")
    os.write(
        stderr,
        f"\n+++ {nodeid} is still running after {limit:.0f}s ({ENV}, {worker}); the stacks of every "
        "thread follow, then the process exits\n".encode(),
    )
    faulthandler.dump_traceback(file=stderr, all_threads=True)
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
