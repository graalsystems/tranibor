# SPDX-License-Identifier: Apache-2.0
"""Whether an installed assistant's bound needs can actually offer their tools (S63-89, ADR 0133 amendment).

A binding the connector fits (`assistants.binding_problems`) can still offer no tool in a conversation:
the organisation keeps a `required` operation of the need `forbidden`, `approval` for a `read` need (the
connector type's own floor counts, `connectors.human_floor`), or restricts it to `groups`, which a
discussion's personal space never carries. The broker drops all three from a conversation's read tools
(`conversation_needs.need_tools`, `broker._tools_of_connectors`), so the need offers nothing for them. This is
the same for every person, so it is a readiness item and the installation is not `ready`. For an optional
need, it is a warning.

Reach is not a reason for a need's reads and inline writes: a bound need reaches its connector whatever the
connector's availability (`conversation_needs`), so a `selected_projects` connector the person's personal
space was never turned on for still serves the installation's discussions. It stays one for a write governed
in the console under the connector's own identity: that write becomes an action of the person's space,
judged against that space when proposed and when run, so a discussion proposes it only where the connector
is turned on for the person's space (`conversation_actions.governed_proposable`). `unproposable_item` is the
warning (`need_unreachable`) that names the audience members it leaves out.

The audience's personal spaces are read in the platform scope (`in_platform_scope`): RLS shows a personal
space to its owner alone (ADR 0134), so an administrator's request would see only their own and count everyone
else as having none (#2744). Only the ids are read there, and only for this organisation. Which spaces the
connector is turned on for needs no such scope: `org_connector_projects` is isolated per organisation.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import wire

from ..db.models import (
    AssistantInstallation,
    AssistantToolBinding,
    ConnectorOperation,
    Membership,
    Organization,
    OrgConnector,
    Project,
    User,
)
from ..db.models.connectors import OrgConnectorProject
from ..db.session import in_platform_scope
from ..schemas.assistants import AssistantReadinessItem
from .assistant_access import MEMBERS
from .catalogue_rights import SELECTED_PROJECTS
from .connectors import human_floor
from .human_groups import groups_for_org
from .org_groups import table_groups_by_user

FORBIDDEN, APPROVAL = "forbidden", "approval"
#: How many people a warning names; the rest are counted.
NAMED = 5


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


def _audience(row: AssistantInstallation, org_slug: str) -> set[str]:
    """The audience's groups under every name a person may carry them by: as written, and bare when namespaced
    for this organisation (`tranibor:acme:finance` is also `finance`)."""
    names: set[str] = set()
    for ref in row.audience_groups:
        names.add(ref)
        named = wire.group_org_and_name(ref)
        if named is not None and named[0] == org_slug:
            names.add(named[1])
    return names


async def _audience_spaces(
    session: AsyncSession, row: AssistantInstallation
) -> dict[str, tuple[User, str | None]]:
    """user id -> (the audience member, the id of their personal space or None)."""
    organisation = await session.get(Organization, row.org_id)
    assert organisation is not None
    audience = _audience(row, organisation.slug)
    everyone = MEMBERS in row.audience_groups
    in_table = await table_groups_by_user(session, row.org_id)
    members = (
        await session.execute(
            select(User)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.org_id == row.org_id)
        )
    ).scalars()
    found: dict[str, tuple[User, str | None]] = {}
    for user in members:
        carried = groups_for_org(user.groups, organisation.slug) | in_table.get(user.id, set())
        if everyone or carried & audience:
            found[user.id] = (user, None)
    async with in_platform_scope(session):  # every member's space, not only the caller's (module docstring)
        spaces = (
            await session.execute(
                select(Project.owner_user_id, Project.id).where(
                    Project.org_id == row.org_id,
                    Project.kind == "personal",
                    Project.owner_user_id.in_(list(found)),
                )
            )
        ).all()
    for owner, space in spaces:
        if owner in found:
            found[owner] = (found[owner][0], space)
    return found


def governed_by_service(binding: AssistantToolBinding, tool: dict[str, Any]) -> bool:
    """A write need a discussion proposes as a governed action: `console` approval, the connector's identity
    (`conversation_actions.governed_proposable`)."""
    return tool.get("access") == "write" and binding.approval == "console" and binding.identity == "service"


async def unproposable_item(
    session: AsyncSession, row: AssistantInstallation, need: str, connector: OrgConnector
) -> AssistantReadinessItem | None:
    """A warning when the `selected_projects` connector of a write need governed under the connector's own
    identity is not turned on for an audience member's personal space, or when some members have no space
    yet: their discussions do not propose the need's writes. `None`: every discussion proposes them."""
    if connector.availability != SELECTED_PROJECTS:
        return None
    people = await _audience_spaces(session, row)
    # The organisation's scope is enough here: `org_connector_projects` is isolated per organisation, not per
    # space, so the administrator's request sees the rows of every member's space.
    on = set(
        (
            await session.execute(
                select(OrgConnectorProject.project_id).where(
                    OrgConnectorProject.org_id == connector.org_id,
                    OrgConnectorProject.connector_id == connector.id,
                )
            )
        ).scalars()
    )
    lacking = sorted(user.email for user, space in people.values() if space is not None and space not in on)
    spaceless = sum(1 for _, space in people.values() if space is None)
    if not lacking and not spaceless:
        return None
    parts = []
    if lacking:
        named = ", ".join(lacking[:NAMED]) + (
            f" and {len(lacking) - NAMED} more" if len(lacking) > NAMED else ""
        )
        parts.append(f"it is not turned on for the personal space of {named}")
    if spaceless:
        parts.append(f"{spaceless} member(s) of the audience have no personal space yet")
    return AssistantReadinessItem(
        kind="need_unreachable",
        need=need,
        message=(
            f"`{connector.name}` is restricted to selected projects (need `{need}`): {'; '.join(parts)}. "
            "The need's writes are approved in the console as actions of the person's space, so those "
            "discussions do not propose them (its reads still serve them): turn the connector on for each "
            "person's space, or make it available to all projects"
        ),
        fix_by="org_admin",
        groups=[],
    )
