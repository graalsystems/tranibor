# SPDX-License-Identifier: Apache-2.0
"""An installed assistant's sources, as one person of its audience sees them (S63-88).

The manifest says what each need reads and which operations it uses (`assistant_catalogue.needs_of`); the
installation says which connector each need is bound to. This module puts the two together for the
person's Sources tab: the connector's name and type, whether the person's conversations can reach it (a
conversation runs in the person's own space, ADR 0134: a connector open to every project, one turned on for
that space, or since S63-89 one whose binding an administrator made while it was `selected_projects`,
`lifts_availability`), and, operation by operation, whether a call can be made (the connector serves it, the
organisation does not keep it `forbidden`, and the installation did not switch it off, OR-1210).

It reveals no configuration, secret or error text; a link to the connector's page is offered only to a
person who may read the organisation's connectors.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AssistantInstallation, ConnectorOperation, Organization, User
from ..rbac import Permission, Principal
from ..schemas.assistant_catalogue import AssistantNeed, AssistantNeedConnector, AssistantNeedOperation
from .assistant_catalogue import needs_of
from .assistants import bindings_of
from .catalogue_rights import SELECTED_PROJECTS, enabled_ids
from .personal_spaces import find_personal_space

#: The organisation's policy that closes an operation to every call.
FORBIDDEN = "forbidden"


async def _reachable_ids(session: AsyncSession, principal: Principal, organisation: Organization) -> set[str]:
    """The `selected_projects` connectors turned on for the person's own space; empty while it does not
    exist yet (it is created by the first conversation)."""
    user = await session.get(User, principal.user_id) if principal.user_id else None
    if user is None:
        return set()
    space = await find_personal_space(session, organisation, user)
    return await enabled_ids(session, space) if space is not None else set()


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
    enabled = await _reachable_ids(session, principal, organisation)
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
        # OR-1210: an operation switched off for this installation is not callable here, whatever the
        # connector's rule; one switched on is still under that rule.
        off = set(binding.disabled_operations or [])
        operations = [
            AssistantNeedOperation(
                name=o.name,
                access=served[o.name][0] if o.name in served else o.access,
                available=o.name in served and served[o.name][1] != FORBIDDEN and o.name not in off,
                disabled=o.name in off,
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
                        # S63-89: an administrator's binding lifts `selected_projects` (ADR 0133 amendment);
                        # any other binding follows the connector's availability (ADR 0074).
                        reachable=connector.availability != SELECTED_PROJECTS
                        or binding.lifts_availability
                        or connector.id in enabled,
                        link=may_read,
                    ),
                }
            )
        )
    return found
