# SPDX-License-Identifier: Apache-2.0
"""What the tests of a conversation on a runner share (S89-37, S89-97): who asks, the journal, the end."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from sqlalchemy import select


async def _principal(email: str) -> Any:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal, Role

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        return Principal(user_id=user.id, email=email, org_roles={"northwind": Role.ORG_ADMIN})


async def _journal(conversation: str, type_: str | None = None) -> list[dict[str, Any]]:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        query = select(AgentSessionEvent).where(AgentSessionEvent.session_id == conversation)
        if type_ is not None:
            query = query.where(AgentSessionEvent.type == type_)
        rows = (await session.execute(query.order_by(AgentSessionEvent.seq))).scalars()
        return [{"type": r.type, **dict(r.payload)} for r in rows]


async def _final(run: Any) -> dict[str, Any]:
    """The last event of a started turn, once it ended."""
    assert run.task is not None
    await asyncio.wait_for(asyncio.shield(run.task), timeout=15)
    name, data = run.events[-1]
    return {"event": name, **json.loads(data)}
