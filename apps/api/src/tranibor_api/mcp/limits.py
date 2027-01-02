# SPDX-License-Identifier: Apache-2.0
"""What bounds the door: the rate per token, the writes per day, the size of the results."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.mcp_writes_setting import DEFAULT, mcp_writes_per_day_of

from ..db.models import AuditLog, Organization
from ..rate_limit import RateLimiter

if TYPE_CHECKING:
    from .caller import Caller

#: Per token and per replica: a client in a loop stops, a person in a hurry does not feel it.
CALLS_PER_MINUTE = 120
#: Per person and per day where the organisation chose nothing: an agent loop that would create work items
#: stops the same day, and a person whose assistants work side by side does not feel it.
WRITES_PER_DAY = DEFAULT
#: Under the 25,000 tokens Claude Code accepts per tool result.
MAX_SIZE = 60_000

RATE_LIMITER = RateLimiter(CALLS_PER_MINUTE)


def truncate(text: str, size: int = MAX_SIZE) -> str:
    if len(text) <= size:
        return text
    return text[:size] + f"\n\n[result_truncated: {len(text) - size} characters omitted]"


async def write_budget(session: AsyncSession, caller: Caller, org: str | None = None) -> int:
    """How many writes the caller may make in 24 hours through the MCP and A2A doors.

    A machine account's is its own (ADR 0131). A person's is their organisation's setting: that of the door
    (`org`) when it serves one organisation, else the lowest of the organisations they belong to, since
    their writes are counted together."""
    if caller.writes_per_day is not None:
        return caller.writes_per_day
    principal = caller.principal
    slugs = {org} if org else set(principal.org_roles) | {k.split("/", 1)[0] for k in principal.project_roles}
    if not slugs:
        return WRITES_PER_DAY
    chosen = await session.execute(select(Organization.settings).where(Organization.slug.in_(slugs)))
    return min((mcp_writes_per_day_of(settings) for settings in chosen.scalars()), default=WRITES_PER_DAY)


async def _written(session: AsyncSession, user_id: str) -> list[datetime]:
    """When the person wrote through the doors in the last 24 hours, oldest first, read from the audit:
    nothing else to keep."""
    since = utcnow() - timedelta(days=1)
    rows = await session.execute(
        select(AuditLog.ts, AuditLog.payload)
        .where(
            # The A2A door's writes (ADR 0078) count against the same daily budget.
            AuditLog.action.in_(("mcp.call", "a2a.call")),
            AuditLog.actor_id == user_id,
            AuditLog.ts >= since,
        )
        .order_by(AuditLog.ts)
    )
    keys = ("write", "ecriture")  # lang: fr-ok — the audit key persisted before S45-39 (ADR 0098 §4)
    return [ts for ts, payload in rows if any((payload or {}).get(key) for key in keys)]


async def writes_today(session: AsyncSession, user_id: str) -> int:
    """The writes made through the doors in the last 24 hours."""
    return len(await _written(session, user_id))


async def budget_refusal(session: AsyncSession, caller: Caller, org: str | None = None) -> str | None:
    """Why the caller may not write now, when the next write is possible and who changes the limit; `None`
    while they may."""
    budget = await write_budget(session, caller, org)
    written = await _written(session, caller.principal.user_id)
    if len(written) < budget:
        return None
    # The write that leaves the 24 hours and brings the count under the budget.
    free = written[len(written) - budget] + timedelta(days=1)
    who = (
        "an administrator sets this account's budget"
        if caller.writes_per_day is not None
        else "an administrator of the organisation changes the limit in its settings"
    )
    return (
        f"budget_exhausted: {budget} writes a day through MCP and A2A, all your clients together. "
        f"The next one is possible at {free:%Y-%m-%d %H:%M} UTC; {who}."
    )
