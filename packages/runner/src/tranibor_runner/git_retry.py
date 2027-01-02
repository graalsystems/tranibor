# SPDX-License-Identifier: Apache-2.0
"""Which git failures are the network's, and how long the runner waits them out (TRANIBOR-23, ADR 0402).

The push, the clone and the fetches go out through the egress proxy, which cuts its open tunnels when the
platform restarts. A call cut that way is tried again for a bounded time; a refusal of the forge never is.
Git exits 128 for everything, so the TEXT of a failed call is what tells them apart. Classification only
reads text: nothing it holds is ever run, and the tail of an output kept in the journal goes through the
caller's redaction first."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .workspace import CommandResult

#: The pauses before each new try of a push or a fetch of the work: nine tries over about five minutes, beside
#: the tries' own timeouts, enough for a rolling update of the egress proxy and the API.
GIT_RETRY_DELAYS: tuple[float, ...] = (5.0, 10.0, 20.0, 30.0, 60.0, 60.0, 60.0, 60.0)

#: The whole time a call may spend retrying (seconds), checked before each new try. The tries' own timeouts
#: (300 s for a push, 600 s for a fetch) count against it. The FIRST try keeps its timeout whatever the
#: budget says, so one try that hangs can still run past it: the budget bounds the retries, not the first try.
GIT_RETRY_BUDGET_S = 600.0

#: `fetch_base` is tolerated when it fails (the run goes on without it) and runs twice a step: a shorter
#: schedule, so that an outage adds about a minute to each call, not five.
FETCH_BASE_RETRY_DELAYS: tuple[float, ...] = (5.0, 10.0, 20.0)
FETCH_BASE_RETRY_BUDGET_S = 90.0

#: The exit code `run_command` gives a command it killed at its own timeout.
TIMEOUT_EXIT = 124

_TRANSIENT = re.compile(
    "|".join(
        (
            r"could not resolve host",
            r"connection (?:refused|reset|timed out)",
            r"failed to connect",
            r"unable to access .*(?:could not resolve|connection|timed out|failed to connect|empty reply)",
            r"rpc failed",
            r"early eof",
            r"the remote end hung up unexpectedly",
            r"http/2 stream \d+ was not closed cleanly",
            r"received http code 5\d\d from proxy after connect",
            r"proxy connect aborted",
            r"the requested url returned error: 50[0234]",
            r"ssl_error_syscall",
            r"gnutls_handshake\(\) failed",
            r"operation timed out",
        )
    ),
    re.IGNORECASE | re.DOTALL,
)

_REFUSAL = re.compile(
    "|".join(
        (
            r"authentication failed",
            r"could not read username",
            r"invalid username or token",
            r"returned error: 40[134]",
            r"repository not found",
            r"permission denied",
            r"non-fast-forward",
            r"fetch first",
            r"\[rejected\]",
            r"\[remote rejected\]",
            r"protected branch",
            r"pre-receive hook declined",
            r"hook declined",
            r"gh006",
            r"gh013",
            r"does not appear to be a git repository",
        )
    ),
    re.IGNORECASE,
)


class FailureKind(StrEnum):
    TRANSIENT = "transient"
    REFUSED = "refused"


def classify(failure: CommandResult) -> FailureKind:
    """What a failed git call was: `TRANSIENT` when the network cut it (worth trying again), `REFUSED` when
    the forge, the credentials or the repository said no, and for any failure this does not know: an unknown
    failure is never looped on. A refusal wins when both kinds appear in one output."""
    text = failure.output
    if _REFUSAL.search(text):
        return FailureKind.REFUSED
    if failure.code == TIMEOUT_EXIT or _TRANSIENT.search(text):
        return FailureKind.TRANSIENT
    return FailureKind.REFUSED


@dataclass(slots=True)
class Tried:
    """A git call and what the retries made of it: its last result, how many tries it took, and whether the
    failure it ended on was the network's (spending the whole schedule was then the only reason to stop)."""

    result: CommandResult
    attempts: int = 1
    retryable: bool = False


#: Told of each retry, before its pause: `{phase, attempt, delay_s, output}` (the output's tail, redacted).
OnRetry = Callable[[dict[str, Any]], Awaitable[None]]


async def run_with_retries(
    call: Callable[[], Awaitable[CommandResult]],
    *,
    phase: str,
    delays: tuple[float, ...] = GIT_RETRY_DELAYS,
    budget_s: float = GIT_RETRY_BUDGET_S,
    on_retry: OnRetry | None = None,
    redact: Callable[[str], str] = lambda text: text,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> Tried:
    """`call`, tried again after each of `delays` while it fails for the network's reason, and while the
    pause still fits in `budget_s` (the time already spent counts). A call that succeeds, or fails for any
    other reason, is returned as it is: one try for a refusal."""
    started = clock()
    attempts = 0
    while True:
        attempts += 1
        result = await call()
        if result.ok:
            return Tried(result, attempts, retryable=False)
        if classify(result) is not FailureKind.TRANSIENT:
            return Tried(result, attempts, retryable=False)
        if attempts > len(delays):
            return Tried(result, attempts, retryable=True)
        delay = delays[attempts - 1]
        if clock() - started + delay >= budget_s:
            return Tried(result, attempts, retryable=True)
        if on_retry is not None:
            tail = redact(result.output)[-300:]
            await on_retry({"phase": phase, "attempt": attempts, "delay_s": delay, "output": tail})
        await sleep(delay)
