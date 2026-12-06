# SPDX-License-Identifier: Apache-2.0
"""A proposal of an assistant, stored as a row (shared by the tests of what waits for a person)."""

from __future__ import annotations

from sqlalchemy import select


async def _proposal(conversation_id: str, user_email: str, summary: str, *, kind: str = "write") -> str:
    """A write or a launch an assistant proposed (the fake of this kind: a row, nothing reaches a source)."""
    from tranibor_api.db.models import AgentSessionRecord, ConversationAction, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation_id)
        user = (await session.execute(select(User).where(User.email == user_email))).scalar_one()
        assert record is not None
        row = ConversationAction(
            org_id=record.org_id,
            conversation_id=conversation_id,
            user_id=user.id,
            need="orders" if kind == "write" else "intake",
            operation="commander_poste" if kind == "write" else "start",
            arguments={},
            summary=summary,
            status="proposed",
            kind=kind,
            target={"project": "billing-api", "workflow": "intake"} if kind == "launch" else None,
        )
        session.add(row)
        await session.flush()
        return row.id
