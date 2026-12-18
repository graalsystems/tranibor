# SPDX-License-Identifier: Apache-2.0
"""Audit log: every mutation leaves a trace, and that trace belongs to an organisation.

`org_id` is a **mandatory** argument. That is deliberate: until 2026-09-26, `audit_log` had no
organisation column, was not under RLS, and `GET /audit` filtered nothing, so a `project_owner` of
one organisation read the audit of all the others. Making the argument mandatory turns
`mypy --strict` into the guard: a new call that forgets the organisation does not compile. `None`
remains lawful, but it has to be written, and it means "platform event, visible only to a session
of scope `*`".
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from .db.models import AuditLog
from .rbac import Principal

#: The door a call came through while a route's own function runs for it (ADR 0311 point 4): `mcp` for the MCP
#: door's tools. Every row written meanwhile carries it as `canal`, as `workitem.create` does for the door.
_CHANNEL: ContextVar[str | None] = ContextVar("audit_channel", default=None)


@contextmanager
def through(channel: str) -> Iterator[None]:
    """The rows recorded inside the block name `channel` as their `canal`, unless they name one themselves."""
    token = _CHANNEL.set(channel)
    try:
        yield
    finally:
        _CHANNEL.reset(token)


async def record(
    session: AsyncSession,
    principal: Principal | None,
    action: str,
    *,
    org_id: str | None,
    target_type: str | None = None,
    target_id: str | None = None,
    **payload: Any,
) -> AuditLog:
    channel = _CHANNEL.get()
    if channel is not None:
        payload.setdefault("canal", channel)
    entry = AuditLog(
        actor_id=principal.user_id if principal else None,
        actor_kind=principal.kind if principal else "system",
        org_id=org_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        payload=payload,
        ts=utcnow(),
    )
    session.add(entry)
    return entry
