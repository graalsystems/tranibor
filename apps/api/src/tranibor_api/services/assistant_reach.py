# SPDX-License-Identifier: Apache-2.0
"""Whether an installed assistant's bound needs can actually offer their tools (S63-89, ADR 0133 amendment).

A binding the connector fits (`assistants.binding_problems`) can still offer no tool in a conversation:
the organisation keeps a `required` operation of the need `forbidden`, `approval` for a `read` need (the
connector type's own floor counts, `connectors.human_floor`), or restricts it to `groups`, which a
discussion's personal space never carries. The broker drops all three from a conversation's read tools
(`conversation_needs.need_tools`, `broker._tools_of_connectors`), so the need offers nothing for them. This is
the same for every person, so it is a readiness item and the installation is not `ready`. For an optional
need, it is a warning.

Reach is not a reason any more: a bound need reaches its connector whatever the connector's availability
(`conversation_needs`), so a `selected_projects` connector the person's personal space was never turned on
for still serves the installation's discussions. `need_unreachable` stays in the contract and is no longer
produced.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ConnectorOperation, OrgConnector
from ..schemas.assistants import AssistantReadinessItem
from .connectors import human_floor

FORBIDDEN, APPROVAL = "forbidden", "approval"


async def closed_operations(
    session: AsyncSession, connector: OrgConnector, tool: dict[str, Any]
) -> dict[str, str]:
    """operation -> why the organisation keeps it closed to a conversation: `forbidden`, `approval` for a
    `read` need, or restricted to groups. An operation the connector does not serve is `binding_problems'`
    to say."""
    rows = (
        await session.execute(
            select(ConnectorOperation.name, ConnectorOperation.policy, ConnectorOperation.groups).where(
                ConnectorOperation.connector_id == connector.id,
                ConnectorOperation.name.in_([str(o) for o in tool.get("operations") or []]),
            )
        )
    ).all()
    closed = {FORBIDDEN} | ({APPROVAL} if tool.get("access") == "read" else set())
    found: dict[str, str] = {}
    for name, policy, groups in sorted(rows, key=lambda row: str(row[0])):
        effective = human_floor(connector, name, policy)
        if effective in closed:
            found[name] = "forbidden" if effective == FORBIDDEN else "under approval"
        elif groups:
            found[name] = (
                "restricted to the groups "
                + ", ".join(f"`{g}`" for g in sorted(str(g) for g in groups))
                + ", which a discussion's personal space does not carry"
            )
    return found


def closed_item(need: str, connector: OrgConnector, closed: dict[str, str]) -> AssistantReadinessItem:
    return AssistantReadinessItem(
        kind="need_closed",
        need=need,
        message=(
            f"`{connector.name}` keeps "
            + ", ".join(f"`{op}` ({why})" for op, why in closed.items())
            + f" (need `{need}`): the need offers no tool for them; open them in the connector's operations"
        ),
        fix_by="org_admin",
        groups=[],
    )
