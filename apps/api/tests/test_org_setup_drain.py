# SPDX-License-Identifier: Apache-2.0
"""`org_setup.drain` waits for the setups of the running loop, and returns (#2801).

The `app` fixture of the test kit drains the setups a new organisation starts after its creation's answer
(OR-1204-18). A setup leaves the set through a done callback its own loop runs: one that ended on a loop
that never ran it stayed in the set, done, and `drain` spun on it without yielding. A local run of the
nightly's core-without-plugins suite hung there (`test_edition.py`, in the fixture's teardown).
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Coroutine
from typing import Any

from tranibor_api.services import org_setup


async def _ended() -> None:
    return None


async def _never() -> None:
    await asyncio.Event().wait()


def _left_by_another_loop(body: Callable[[], Coroutine[Any, Any, None]], *, run: bool) -> asyncio.Task[None]:
    """A setup task of a loop now closed, in the set without the callback that would have removed it."""
    loop = asyncio.new_event_loop()
    task = loop.create_task(body())
    if run:
        loop.run_until_complete(task)
    else:
        loop.run_until_complete(asyncio.sleep(0))
    loop.close()
    org_setup._tasks.add(task)
    return task


def _drains_within(seconds: float) -> bool:
    """`drain` on a fresh loop, in a thread: a drain that spins without yielding cannot be timed out on its
    own loop."""
    thread = threading.Thread(target=asyncio.run, args=(org_setup.drain(),), daemon=True)
    thread.start()
    thread.join(seconds)
    return not thread.is_alive()


def test_a_setup_that_ended_where_its_callback_never_ran_does_not_hold_the_drain() -> None:
    task = _left_by_another_loop(_ended, run=True)
    try:
        assert _drains_within(10), "drain spun on a setup that had ended"
        assert task not in org_setup._tasks
    finally:
        org_setup._tasks.discard(task)  # lets a spinning drain end


def test_a_setup_of_a_closed_loop_is_dropped_not_waited_for() -> None:
    task = _left_by_another_loop(_never, run=False)
    try:
        assert _drains_within(10)
        assert task not in org_setup._tasks
    finally:
        org_setup._tasks.discard(task)


async def test_a_setup_of_the_running_loop_is_waited_for() -> None:
    done = asyncio.Event()

    async def setup() -> None:
        await asyncio.sleep(0.05)
        done.set()

    task = asyncio.get_running_loop().create_task(setup())
    org_setup._tasks.add(task)
    task.add_done_callback(org_setup._tasks.discard)
    await asyncio.wait_for(org_setup.drain(), 10)
    assert done.is_set() and not org_setup._tasks
