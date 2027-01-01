# SPDX-License-Identifier: Apache-2.0
"""The pass of every minute of apps (S112-12): what expires, what waits to be made, what is kept too long.

Every replica runs the loop; an advisory lock lets one at a time do the round. Each step is another story's
function, in its module, with one signature: `(settings, *, now) -> int`. It opens its own sessions, so that
one that fails leaves the others, and the lock, untouched.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from datetime import datetime

from sqlalchemy import text
from tranibor_core import utcnow

from ...config import Settings
from ...db.session import session_scope
from ...logging import get_logger
from . import exports, outbox, requests, uploads, versions

log = get_logger("tranibor.apps")

INTERVAL_S = 60.0
#: The pass's own number for `pg_try_advisory_xact_lock`.
LOCK_NUMBER = int.from_bytes(hashlib.sha256(b"apps-passes").digest()[:8], "big", signed=True)
#: SQLite has one process: a lock of its own does there what the advisory lock does on PostgreSQL.
_LOCAL_LOCK = asyncio.Lock()

Step = Callable[..., Awaitable[int]]


def _steps() -> tuple[tuple[str, Step], ...]:
    """The five, in order, read from their modules at each round."""
    return (
        ("uploads.purge", uploads.purge),
        ("requests.purge", requests.purge),
        ("outbox.expire", outbox.expire),
        ("exports.run", exports.run),
        ("versions.forget", versions.forget),
    )


async def _run_steps(settings: Settings, now: datetime) -> dict[str, int]:
    done: dict[str, int] = {}
    for name, step in _steps():
        try:
            done[name] = await step(settings, now=now)
        except Exception as failure:  # one step never stops the next
            log.warning("apps.pass_failed", step=name, error=type(failure).__name__)
            continue
        if done[name]:
            log.info("apps.pass", step=name, done=done[name])
    return done


async def run_pass(settings: Settings, *, now: datetime | None = None) -> dict[str, int] | None:
    """One round: what each step that did not fail says it did, or None when another replica is at it."""
    now = now or utcnow()
    if settings.is_sqlite:
        if _LOCAL_LOCK.locked():
            return None
        async with _LOCAL_LOCK:
            return await _run_steps(settings, now)
    # The transaction holds the lock for the length of the round, and nothing else.
    async with session_scope() as session:
        taken = await session.execute(text("SELECT pg_try_advisory_xact_lock(:n)"), {"n": LOCK_NUMBER})
        if not taken.scalar_one():
            return None
        return await _run_steps(settings, now)


async def apps_loop(settings: Settings, interval_s: float = INTERVAL_S) -> None:
    """The background task of every replica: a round at start, then one per interval."""
    while True:
        try:
            await run_pass(settings)
        except asyncio.CancelledError:
            raise
        except Exception as failure:
            log.warning("apps.round_failed", error=type(failure).__name__)
        await asyncio.sleep(interval_s)
