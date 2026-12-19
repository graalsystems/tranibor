# SPDX-License-Identifier: Apache-2.0
"""What `offload.run` awaits is bounded while the worker pool starts (finding #3184).

A worker of the suite waited 40 minutes at a test's teardown, with the pool's child still starting: the
caller was cancelled and the loop could not end it. The scenarios below run on an event loop of their own in
a thread the test watches, so that a regression fails in seconds instead of holding the suite.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from typing import Any

import pytest

#: What a loop may take to end once its caller is cancelled: a few seconds, not the job's timeout.
BOUND_S = 4.0


def noop() -> None:
    """The job: never run here, the pool is a fake."""


class _StartingPool:
    """A pool whose start does not return until `release` is set, as a child that does not come up."""

    def __init__(self, release: threading.Event) -> None:
        self.release = release
        self.jobs: list[Future[Any]] = []

    def submit(self, fn: Callable[..., Any], *args: Any) -> Future[Any]:
        self.release.wait(30)
        job: Future[Any] = Future()
        self.jobs.append(job)
        return job


def _on_a_loop_of_its_own(
    scenario: Callable[[], Coroutine[Any, Any, None]], release: threading.Event
) -> float:
    """The seconds the loop took to run `scenario` and close, or a failure when it is still running after
    `BOUND_S`: the whole run is `asyncio.run`, whose close cancels what is left and waits for it."""
    errors: list[BaseException] = []

    def run() -> None:
        try:
            asyncio.run(scenario())
        except BaseException as exc:  # the test's thread reports it
            errors.append(exc)

    began = time.monotonic()
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(BOUND_S)
    still_running = thread.is_alive()
    release.set()  # a start that is blocked ends, whatever the verdict
    thread.join(10)
    assert not still_running, f"the loop was still running {BOUND_S} s after its caller was cancelled"
    assert not errors, errors
    return time.monotonic() - began


@pytest.fixture
def starting(monkeypatch: pytest.MonkeyPatch) -> tuple[_StartingPool, threading.Event]:
    from tranibor_api.knowledge import offload

    release = threading.Event()
    pool = _StartingPool(release)
    monkeypatch.setattr(offload, "_executor", lambda: pool)
    monkeypatch.setattr(offload, "shutdown", lambda: None)
    return pool, release


def test_a_caller_cancelled_while_the_pool_starts_does_not_wait_for_it(
    starting: tuple[_StartingPool, threading.Event],
) -> None:
    """The pool's start blocks; the caller is cancelled; the loop ends at once. The job it had queued is
    cancelled when the start returns."""
    from tranibor_api.knowledge import offload

    pool, release = starting

    async def scenario() -> None:
        caller = asyncio.create_task(offload.run(noop))
        await asyncio.sleep(0.2)
        caller.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await caller

    assert _on_a_loop_of_its_own(scenario, release) < BOUND_S
    deadline = time.monotonic() + BOUND_S
    while not pool.jobs and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(pool.jobs) == 1 and pool.jobs[0].cancelled(), "the job of a caller that left stays queued"


def test_the_timeout_covers_the_start_of_the_pool(starting: tuple[_StartingPool, threading.Event]) -> None:
    """A pool that does not start is a timeout of the job, like a job that does not end."""
    from tranibor_api.knowledge import offload

    _, release = starting

    async def scenario() -> None:
        with pytest.raises(TimeoutError):
            await offload.run(noop, timeout_s=0.3)

    assert _on_a_loop_of_its_own(scenario, release) < BOUND_S
