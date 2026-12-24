# SPDX-License-Identifier: Apache-2.0
"""What happens to the running turns of discussions when this process is told to stop.

A turn is computed in the memory of the API process that received it. A process that is told to stop
(a new version, a node drained) takes no new turn, waits `turn_drain_s` for the running ones, then cancels
those left the way a person's Stop does: the spend is booked, the key revoked, the lease freed, the person's
message kept with a note that the turn stopped, which the console offers to try again, on any replica.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import structlog

from ..errors import ApiError

log = structlog.get_logger()

#: After the wait, how long the cancelled turns have to book their spend and free their discussion.
SETTLE_S = 30.0
#: The pause between two looks at what still runs.
POLL_S = 0.2


class _State:
    draining = False


#: The discussions whose turn this process cancelled because it stops.
_interrupted: set[str] = set()


def draining() -> bool:
    return _State.draining


def reset() -> None:
    """A process that starts serving again (a test) takes turns."""
    _State.draining = False
    _interrupted.clear()


def refuse_if_draining() -> None:
    """503 for a turn that reaches a process about to stop: another replica takes the next try."""
    if _State.draining:
        raise ApiError(
            503,
            "Restarting",
            "this server is restarting: send the message again in a few seconds",
            extra={"code": "api_restarting"},
        )


def was_interrupted(conversation_id: str) -> bool:
    """Whether the cancel a turn of `conversation_id` just took is this process stopping."""
    return conversation_id in _interrupted


def _running() -> set[asyncio.Future[Any]]:
    """The turns, what publishes their answers to who follows them, and the bookings still waiting."""
    from . import conversation_turns, conversations, turn_follow

    held: set[asyncio.Future[Any]] = {*conversation_turns._RUNNING.values(), *conversations._SETTLING}
    held.update(run.task for run in turn_follow._RUNS.values() if run.task is not None)
    return {task for task in held if not task.done()}


async def _wait(seconds: float, forced: Callable[[], bool]) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    while _running() and loop.time() < deadline and not forced():  # noqa: ASYNC110 - many tasks, new ones
        await asyncio.sleep(POLL_S)


async def drain(timeout_s: float, *, forced: Callable[[], bool] = lambda: False) -> int:
    """Stops taking turns, waits up to `timeout_s` for the running ones, cancels the rest and waits for
    them to settle. Returns how many it cancelled. `forced` ends the wait (a second interrupt)."""
    from . import conversation_turns

    _State.draining = True
    if not _running():
        return 0
    log.info("turns.draining", running=len(_running()), timeout_s=timeout_s)
    await _wait(timeout_s, forced)
    cancelled = 0
    for conversation_id, task in list(conversation_turns._RUNNING.items()):
        _interrupted.add(conversation_id)
        if conversation_turns.cancel_once(task):
            cancelled += 1
        else:
            _interrupted.discard(conversation_id)  # already stopping for another reason
    await _wait(SETTLE_S, forced)
    log.info("turns.drained", cancelled=cancelled, left=len(_running()))
    return cancelled


async def drain_at_exit(timeout_s: float) -> None:
    """The end of the application's lifespan: under `tranibor_api.serve` the turns are drained by now;
    under another server, which closed its connections first, they are waited for or cancelled here."""
    await drain(timeout_s)
    reset()
