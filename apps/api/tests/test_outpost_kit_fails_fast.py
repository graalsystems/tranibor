"""The outpost kit's instance fails the test as soon as it stops (#3647).

A poll that does not answer 200 stops the fake instance for good. Without this, the block went on
waiting for an outpost that no longer polled and failed 30 s later on `outpost_offline`, the real
error only chained under it.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from .kits.outpost_route import serving

pytestmark = pytest.mark.asyncio


class _Daemon:
    """Polls once fine, then its poll fails as a locked database would make it."""

    def __init__(self, *, fails: bool = True) -> None:
        self.polls = 0
        self.fails = fails

    async def calls(self, client: Any, *, endpoints: Any, capacity: int) -> list[Any]:
        self.polls += 1
        if self.fails and self.polls > 1:
            raise AssertionError("poll answered 500: database is locked")
        return []


class _Fake:
    offline = False
    aliases: tuple[str, ...] = ()


async def test_a_stopped_instance_fails_the_block_at_once_with_its_own_error() -> None:
    started = time.monotonic()
    with pytest.raises(AssertionError, match="database is locked"):
        async with serving(None, _Daemon(), _Fake(), every=0.01):  # type: ignore[arg-type]
            await asyncio.sleep(30)  # what a call waiting for the outpost would do
    assert time.monotonic() - started < 5


async def test_a_block_that_ends_first_is_left_alone() -> None:
    daemon = _Daemon(fails=False)
    async with serving(None, daemon, _Fake(), every=0.01):  # type: ignore[arg-type]
        await asyncio.sleep(0.1)
    assert daemon.polls > 1
