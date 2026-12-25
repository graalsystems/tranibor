# SPDX-License-Identifier: Apache-2.0
"""Requests for an MCP server or a plugin: what a member asks, what an administrator answers (ADR 0267)."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record
from ..db.base import utcnow
from ..db.models import McpServerRequest, OrgConnector
from ..rbac import Principal
from ..schemas.mcp_requests import McpRequest

#: A person may have this many requests waiting at once (the egress requests' own ceiling, ADR 0066).
MAX_OPEN_REQUESTS = 20


def target_of_entry(entry_id: str) -> str:
    return f"entry:{entry_id}"


def target_of_url(url: str) -> str:
    return f"url:{url}"


def target_of_plugin(name: str) -> str:
    return f"plugin:{name}"


async def open_request(session: AsyncSession, org_id: str, target: str) -> McpServerRequest | None:
    """The request already waiting for this server, whoever made it."""
    return (
        await session.execute(
            select(McpServerRequest).where(
                McpServerRequest.org_id == org_id,
                McpServerRequest.target == target,
                McpServerRequest.status == "requested",
            )
        )
    ).scalar_one_or_none()


async def count_open(session: AsyncSession, org_id: str, email: str) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(McpServerRequest)
                .where(
                    McpServerRequest.org_id == org_id,
                    McpServerRequest.status == "requested",
                    McpServerRequest.requested_by == email,
                )
            )
        ).scalar_one()
    )


async def plugin_installed(session: AsyncSession, org_id: str, name: str, principal: Principal) -> None:
    """The plugin a member asked for is now installed, by whatever route: their request is answered."""
    row = await open_request(session, org_id, target_of_plugin(name))
    if row is None:
        return
    row.status, row.decided_by, row.decided_at = "approved", principal.email, utcnow()
    await session.flush()
    await record(
        session,
        principal,
        "mcp.request.approve",
        org_id=org_id,
        target_type="mcp_request",
        target_id=row.id,
        plugin=name,
    )


def dto(row: McpServerRequest) -> McpRequest:
    return McpRequest.model_validate(row)


async def installed_entry_ids(session: AsyncSession, org_id: str) -> set[str]:
    """The ids of the library entries the organisation installed (`<id>@<version>` on its connectors)."""
    rows = (
        await session.execute(
            select(OrgConnector.catalogue_entry).where(
                OrgConnector.org_id == org_id, OrgConnector.catalogue_entry.is_not(None)
            )
        )
    ).scalars()
    return {str(entry).partition("@")[0] for entry in rows}
