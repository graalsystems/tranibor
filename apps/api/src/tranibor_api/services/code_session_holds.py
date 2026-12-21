# SPDX-License-Identifier: Apache-2.0
"""Which code session holds a work item (ADR 0344 point 7): one reading, for the handoff and for the item."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import CodeSession, User
from ..schemas.work_item_handoff import HandoffHeldBy


async def held_by_items(session: AsyncSession, item_ids: Sequence[str]) -> dict[str, HandoffHeldBy]:
    """The open code session that holds each of the work items, by item id; an item nobody holds is absent.

    A session nobody beats for is not a hold: its expiry is past. Two queries for the whole page (the
    sessions, then their people), never one per item. The newest open session wins when several are open."""
    if not item_ids:
        return {}
    rows = (
        await session.execute(
            select(CodeSession)
            .where(
                CodeSession.work_item_id.in_(list(item_ids)),
                CodeSession.status == "open",
                CodeSession.expires_at > datetime.now(UTC),
            )
            .order_by(CodeSession.opened_at.asc())
        )
    ).scalars()
    newest: dict[str, CodeSession] = {}
    for row in rows:  # oldest first, so the newest overwrites
        if row.work_item_id is not None:
            newest[str(row.work_item_id)] = row
    if not newest:
        return {}
    people = {
        user.id: user.display_name or user.email
        for user in (
            await session.execute(select(User).where(User.id.in_({row.user_id for row in newest.values()})))
        ).scalars()
    }
    return {
        item_id: HandoffHeldBy(
            code_session_id=row.id, user_display=people.get(row.user_id), since=row.opened_at
        )
        for item_id, row in newest.items()
    }
