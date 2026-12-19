# SPDX-License-Identifier: Apache-2.0
"""CPU-bound work of the knowledge bases runs in a child process, never on the API's event loop.

A worker thread is not enough: pure-Python work (cutting a long document, tokenising, vector maths)
holds the GIL and still slows every request of the process (S39-26: a 1.5 s spin in a thread made a
concurrent GET wait 0.7 s). One spawned worker, niced so that under the pod's CPU limit the API's
own threads win, bounded by a timeout; a worker that dies or hangs is replaced.

What a caller awaits is bounded at every step (finding #3184: a test's teardown waited 40 minutes for a pool
whose child was still starting). The pool is started off the event loop, in a thread nobody joins, and the
timeout covers that start as much as the job; a caller that is cancelled stops waiting at once, whatever
the pool is doing, and the job it had queued is cancelled if it has not begun.
"""

from __future__ import annotations

import asyncio
import contextlib
import multiprocessing
import os
import threading
from concurrent.futures import Future, ProcessPoolExecutor
from typing import Any

from ..logging import get_logger

logger = get_logger("choregos.knowledge.offload")

#: Niceness of the worker; see `conversion.CONVERTER_NICE`.
NICE = 15
#: What a single job may take before the worker is replaced and the job fails.
TIMEOUT_S = 120.0

_pool: ProcessPoolExecutor | None = None
#: The pool is made from the start threads, several at once: one is made.
_made = threading.Lock()


def _lower_priority() -> None:
    with contextlib.suppress(OSError):
        os.nice(NICE)


def _executor() -> ProcessPoolExecutor:
    global _pool  # noqa: PLW0603 - one worker pool per process, like the object store
    with _made:
        if _pool is None:
            _pool = ProcessPoolExecutor(
                max_workers=1, mp_context=multiprocessing.get_context("spawn"), initializer=_lower_priority
            )
        return _pool


def shutdown() -> None:
    """Drops the worker (shutdown, tests); the next job starts a new one."""
    global _pool
    with _made:
        pool, _pool = _pool, None
    if pool is not None:
        for process in list(getattr(pool, "_processes", {}).values()):
            with contextlib.suppress(Exception):
                process.kill()
        pool.shutdown(wait=False, cancel_futures=True)


def _submit(fn: Any, args: tuple[Any, ...]) -> Future[Any]:
    """Starts the pool if need be (it spawns the child) and queues the job: may block, never on the loop."""
    return _executor().submit(fn, *args)


def _started(loop: asyncio.AbstractEventLoop, fn: Any, args: tuple[Any, ...]) -> asyncio.Future[Future[Any]]:
    """The queued job, from a thread of its own that nobody joins (a daemon, not the loop's default executor,
    which a loop waits for when it closes). A caller that went away meanwhile gets its job cancelled."""
    arrived: asyncio.Future[Future[Any]] = loop.create_future()

    def deliver(job: Future[Any] | None, error: BaseException | None) -> None:
        if arrived.cancelled():
            if job is not None:
                job.cancel()
        elif error is not None:
            arrived.set_exception(error)
        else:
            arrived.set_result(job)  # type: ignore[arg-type]

    def work() -> None:
        job: Future[Any] | None = None
        error: BaseException | None = None
        try:
            job = _submit(fn, args)
        except BaseException as exc:  # handed to the caller
            error = exc
        try:
            loop.call_soon_threadsafe(deliver, job, error)
        except RuntimeError:  # the loop is closed: nobody waits for it
            if job is not None:
                job.cancel()

    threading.Thread(target=work, name="knowledge-offload-start", daemon=True).start()
    return arrived


async def run(fn: Any, *args: Any, timeout_s: float | None = None) -> Any:
    """`fn(*args)` in the worker: `fn` and its arguments must be picklable (module level)."""
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(timeout_s or TIMEOUT_S):  # the start of the pool and the job
            job = await _started(loop, fn, args)
            return await asyncio.wrap_future(job, loop=loop)
    except TimeoutError:
        logger.warning("knowledge.offload.timeout", job=getattr(fn, "__name__", "?"))
        shutdown()
        raise
    except Exception as exc:
        if type(exc).__name__ == "BrokenProcessPool":
            shutdown()
        raise
