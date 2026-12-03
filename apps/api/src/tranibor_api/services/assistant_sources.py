# SPDX-License-Identifier: Apache-2.0
"""An installed assistant's sources, as one person of its audience sees them (S63-88).

The manifest says what each need reads and which operations it uses (`assistant_catalogue.needs_of`); the
installation says which connector each need is bound to. This module puts the two together for the
person's Sources tab: the connector's name and type, whether the person's conversations can reach it (a
bound connector always is since S63-89: the binding reaches it from the person's own space, where a
conversation runs, whatever its availability), and, operation by operation, whether a call can be
made (the connector serves it and the organisation does not keep it `forbidden`).

It reveals no configuration, secret or error text; a link to the connector's page is offered only to a
person who may read the organisation's connectors.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AssistantInstallation, ConnectorOperation, Organization
from ..rbac import Permission, Principal
from ..schemas.assistant_catalogue import AssistantNeed, AssistantNeedConnector, AssistantNeedOperation
from .assistant_catalogue import needs_of
from .assistants import bindings_of

#: The organisation's policy that closes an operation to every call.
FORBIDDEN = "forbidden"


async def needs_for(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    row: AssistantInstallation,
    document: dict[str, Any],
) -> list[AssistantNeed]:
    """The manifest's needs, each with its binding as `principal` may see it."""
    needs = needs_of(document)
    bound = {b.need: (b, c) for b, c in await bindings_of(session, row)}
    if not needs:
        return needs
    may_read = principal.can(Permission.PROJECT_READ, organisation.slug)
    found: list[AssistantNeed] = []
    for need in needs:
        pair = bound.get(need.need)
        if pair is None:
            found.append(need.model_copy(update={"bound": False}))
            continue
        binding, connector = pair
        served = {
            name: (access, policy)
            for name, access, policy in (
                await session.execute(
                    select(
                        ConnectorOperation.name, ConnectorOperation.access, ConnectorOperation.policy
                    ).where(ConnectorOperation.connector_id == connector.id)
                )
            ).all()
        }
        operations = [
            AssistantNeedOperation(
                name=o.name,
                access=served[o.name][0] if o.name in served else o.access,
                available=o.name in served and served[o.name][1] != FORBIDDEN,
            )
            for o in need.operations
        ]
        found.append(
            need.model_copy(
                update={
                    "bound": True,
                    "operations": operations,
                    "connector": AssistantNeedConnector(
                        name=connector.name,
                        type=connector.type,
                        enabled=binding.enabled,
                        # S63-89: the binding reaches its connector from the installation's discussions,
                        # `selected_projects` or not (ADR 0133 amendment), so a bound connector is reachable.
                        reachable=True,
                        link=may_read,
                    ),
                }
            )
        )
    return found
