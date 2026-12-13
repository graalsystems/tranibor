"""What the tests of a discussion's files share (S63-69, S63-52): an upload, a table's rows and the tool
results the model read last."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from .conversations import ME

BUDGET = b"# Launch plan\n\n## Budget\n\nThe ZEBRAQUOKKA launch budget is forty thousand euros.\n"


async def upload(client: AsyncClient, conversation: str, name: str, data: bytes) -> Any:
    return await client.post(f"{ME}/{conversation}/files", files={"file": (name, data, "text/plain")})


async def rows(model: Any, **where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        query = select(model)
        for key, value in where.items():
            query = query.where(getattr(model, key) == value)
        return list((await session.execute(query)).scalars())


async def file_audit() -> list[tuple[str, str | None]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AuditLog.action, AuditLog.target_id)
            .where(AuditLog.action.like("conversation.file.%"))
            .order_by(AuditLog.ts, AuditLog.action)
        )
        return [(a, t) for a, t in rows.tuples()]


def tool_results(upstream: Any) -> list[str]:
    (_, last) = upstream.model.requests[-1]
    return [m["content"] for m in last["messages"] if m["role"] == "tool"]
