# SPDX-License-Identifier: Apache-2.0
"""What others read of a personal agent, shown to its owner (S105-21, ADR 0348 §13).

Every read of a personal agent's definition by someone other than its owner leaves `agent.read` in the
organisation's audit log (`agent_access.record_foreign_read`). Its owner reads those rows for their own agent,
on the agent's page: who, when, what, and the version and file when there is one. Nobody else reads them here:
an administrator has the audit log itself. The rows stay where they are, under the organisation's retention;
nothing is copied."""

from __future__ import annotations

from typing import Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Agent, AuditLog, User
from ..errors import forbidden
from ..rbac import Principal
from ..schemas import AgentReadDto, AgentReadList
from .agent_governance import Subject

#: The newest reads shown on the agent's page; the audit log holds the others.
AGENT_READS_SHOWN: Final = 200
READ_ACTION: Final = "agent.read"


async def reads_of(
    session: AsyncSession, principal: Principal, agent: Agent, subject: Subject
) -> AgentReadList:
    """The reads of `agent` by others, newest first, for its owner alone (403 for anyone else)."""
    if subject.owner_id is None or subject.owner_id != principal.user_id:
        raise forbidden("only the agent's owner reads who read it; the audit log holds the reads")
    rows = (
        (
            await session.execute(
                select(AuditLog)
                .where(
                    AuditLog.org_id == agent.org_id,
                    AuditLog.action == READ_ACTION,
                    AuditLog.target_type == "agent",
                    AuditLog.target_id == agent.id,
                )
                .order_by(AuditLog.ts.desc(), AuditLog.id.desc())
                .limit(AGENT_READS_SHOWN + 1)
            )
        )
        .scalars()
        .all()
    )
    shown = rows[:AGENT_READS_SHOWN]
    readers = {row.actor_id for row in shown if row.actor_id}
    emails = (
        dict((await session.execute(select(User.id, User.email).where(User.id.in_(readers)))).tuples().all())
        if readers
        else {}
    )
    return AgentReadList(
        items=[
            AgentReadDto(
                at=row.ts,
                reader=emails.get(row.actor_id) if row.actor_id else None,
                read=str(row.payload.get("read") or "definition"),
                version=row.payload.get("version"),
                path=row.payload.get("path"),
            )
            for row in shown
        ],
        more=len(rows) > AGENT_READS_SHOWN,
    )
