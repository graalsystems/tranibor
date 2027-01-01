# SPDX-License-Identifier: Apache-2.0
"""What the organisation spent, for the monthly cap of a call an app makes (S112-33, ADR 0392 point 5).

The cap sums every customer's project, and an app's session reads one. This module is the whole of what
crosses the wall for it: one number. No row and no project's name leaves the block."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ...db.session import without_the_project_wall
from ..budgets import open_reservations, org_spent_since
from ..confidential import unfiltered


async def spent_and_reserved(session: AsyncSession, org_id: str, since: datetime) -> float:
    """Every project's cost since `since`, plus the caps of the keys still open."""
    # A cap counts every spend: neither the wall nor the filter of confidential projects (ADR 0372).
    async with unfiltered(session), without_the_project_wall(session, "the_organisations_spend"):
        spent = await org_spent_since(session, org_id, since)
        reserved = await open_reservations(session, org_id=org_id)
    return float(spent + reserved)
