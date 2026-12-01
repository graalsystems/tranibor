"""A local Temporal dev server late to answer is started again; any other failure is not hidden (#2356's run).

The SDK gives the server five seconds; under a full parallel run one start took longer and the test using it
errored at setup. `tranibor_testkit.temporal_dev.start_local_dev_server` tries a late start again.
"""

from __future__ import annotations

import pytest
from tranibor_testkit.temporal_dev import start_local_dev_server

LATE = RuntimeError(
    "Failed starting Temporal dev server: ephemeral server at 127.0.0.1:1 did not start within 5s"
)


def _starts(*outcomes: object) -> tuple[list[int], object]:
    calls: list[int] = []

    async def start() -> object:
        calls.append(1)
        outcome = outcomes[len(calls) - 1]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    return calls, start


async def test_a_late_start_is_tried_again() -> None:
    calls, start = _starts(LATE, LATE, "server")
    assert await start_local_dev_server(start) == "server"  # type: ignore[arg-type]
    assert len(calls) == 3


async def test_a_server_always_late_is_said_after_the_last_attempt() -> None:
    calls, start = _starts(LATE, LATE, LATE)
    with pytest.raises(RuntimeError, match="did not start within"):
        await start_local_dev_server(start)  # type: ignore[arg-type]
    assert len(calls) == 3


async def test_another_failure_is_raised_at_once() -> None:
    calls, start = _starts(RuntimeError("download refused"), "server")
    with pytest.raises(RuntimeError, match="download refused"):
        await start_local_dev_server(start)  # type: ignore[arg-type]
    assert len(calls) == 1
