# SPDX-License-Identifier: Apache-2.0
"""When each opened host was last called, so that an administrator knows what may be closed.

The guarded transport notes in memory, at each call it lets through, the rule that opened it
(`tranibor_core.egress.note_call`). The API and each worker process write what they noted every few minutes,
in one short transaction of their own: a call never waits for it, never shares a lock with it, and what a
stopped process had not written yet is a few minutes of one date."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime

import structlog
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.egress import AllowedRule, put_back_calls, take_calls

from ..db.models import NetworkDecision, Organization, OrgEgressRule
from ..db.session import session_scope

log = structlog.get_logger("tranibor.egress")

WRITE_EVERY_SECONDS = 300.0


async def write_calls() -> int:
    """Write down what this process called since the last time: how many rules moved. A date only goes
    forward: another replica may have written a later one."""
    calls = take_calls()
    if not calls:
        return 0
    try:
        return await _write(calls)
    except BaseException:  # a cancelled write too: nothing was committed
        put_back_calls(calls)
        raise


async def _write(calls: dict[tuple[str, str], datetime]) -> int:
    moved = 0
    async with session_scope(orgs="*") as session:
        # In one order everywhere: two processes that write at once wait for each other, never in a circle.
        for (org, host), at in sorted(calls.items()):
            result = await session.execute(
                update(OrgEgressRule)
                .where(
                    OrgEgressRule.org_id.in_(select(Organization.id).where(Organization.slug == org)),
                    OrgEgressRule.host == host,
                    OrgEgressRule.status == "allowed",
                    or_(OrgEgressRule.last_called_at.is_(None), OrgEgressRule.last_called_at < at),
                )
                # Not a change of the rule: its own date stays.
                .values(last_called_at=at, updated_at=OrgEgressRule.updated_at)
                .execution_options(synchronize_session=False)
            )
            moved += int(getattr(result, "rowcount", 0) or 0)
    return moved


async def _write_or_log() -> None:
    try:
        await write_calls()
    except Exception as error:  # a date is information: it never stops the process
        log.warning("egress.calls_not_written", error=f"{type(error).__name__}: {error}"[:200])


async def write_calls_forever(every_s: float = WRITE_EVERY_SECONDS) -> None:
    """Every `every_s` seconds, then once more when the process stops."""
    try:
        while True:
            await asyncio.sleep(every_s)
            await _write_or_log()
    except asyncio.CancelledError:
        with contextlib.suppress(asyncio.CancelledError):
            await _write_or_log()
        raise


async def run_calls(session: AsyncSession, org_id: str) -> list[tuple[str, int, datetime]]:
    """When the agents' runs last reached each host: they call from their own pods, whose proxy counts."""
    rows = (
        await session.execute(
            select(NetworkDecision.host, NetworkDecision.port, func.max(NetworkDecision.last_at))
            .where(NetworkDecision.org_id == org_id, NetworkDecision.decision == "allowed")
            .group_by(NetworkDecision.host, NetworkDecision.port)
        )
    ).tuples()
    return [(host, port, at) for host, port, at in rows]


def last_call(
    rule: AllowedRule, written: datetime | None, runs: list[tuple[str, int, datetime]]
) -> datetime | None:
    """The later of what the platform wrote and what the runs reached through this rule."""
    if "runners" not in rule.used_by:
        return written
    reached = [at for host, port, at in runs if rule.covers(host, port or 443, "runners")]
    return max([*reached, *([written] if written else [])], default=None)
