# SPDX-License-Identifier: Apache-2.0
"""A finding of a marked work item is the run's content: only that work item's readers see it (ADR 0114)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Finding, WorkItem
from ..knowledge.marked import readable
from ..rbac import Principal


async def readable_finding(session: AsyncSession, principal: Principal, row: Finding, org_id: str) -> bool:
    """Whether the caller reads the finding (its project's role is checked apart)."""
    origin = await session.get(WorkItem, row.origin_work_item_id) if row.origin_work_item_id else None
    return origin is None or await readable(session, principal, origin, org_id)
