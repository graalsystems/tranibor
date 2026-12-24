# SPDX-License-Identifier: Apache-2.0
"""A local Temporal server for the tests that need one, started again when it is late.

The SDK gives a server it downloads, the dev server (`WorkflowEnvironment.start_local`) as the one that skips
time (`start_time_skipping`), five seconds to answer, a bound it does not let a caller widen. Under a full
parallel run of the suites the machine is busy and the server can take longer: the test then errors at setup
("did not start within 5s"), though nothing is wrong with it.
A late start is tried again, a few times; any other failure is raised at once.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

#: What the SDK says when the server it started did not answer within its bound.
LATE = "did not start within"
ATTEMPTS = 3


async def start_local_dev_server(
    start: Callable[[], Awaitable[Any]] | None = None, *, attempts: int = ATTEMPTS
) -> Any:
    """`WorkflowEnvironment.start_local()`, tried again when only its start was late."""
    if start is None:
        from temporalio.testing import WorkflowEnvironment

        start = WorkflowEnvironment.start_local
    return await _again_when_late(start, attempts)


async def start_time_skipping_server(**options: Any) -> Any:
    """`WorkflowEnvironment.start_time_skipping()` (timers are instant), tried again when only its start was
    late."""
    from temporalio.testing import WorkflowEnvironment

    return await _again_when_late(lambda: WorkflowEnvironment.start_time_skipping(**options), ATTEMPTS)


async def _again_when_late(start: Callable[[], Awaitable[Any]], attempts: int) -> Any:
    for attempt in range(1, attempts + 1):
        try:
            return await start()
        except RuntimeError as failed:
            if LATE not in str(failed) or attempt == attempts:
                raise
    raise AssertionError("unreachable")  # pragma: no cover
