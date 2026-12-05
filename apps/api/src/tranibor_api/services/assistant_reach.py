# SPDX-License-Identifier: Apache-2.0
"""Whether an installed assistant's bound needs can actually offer their tools (S63-89, ADR 0133 amendment).

A binding the connector fits (`assistants.binding_problems`) can still offer no tool in a conversation:

- **Closed operations** (blocking). The organisation keeps a `required` operation of the need `forbidden`,
  or `approval` for a `read` need. The broker drops both from a conversation's read tools
  (`conversation_needs.need_tools`), so the need offers nothing. This is the same for every person, so it is a
  readiness item and the installation is not `ready`. For an optional need, it is a warning.
- **Reach** (a warning, never blocking). A conversation runs in the person's personal space (ADR 0134), and a
  `selected_projects` connector reaches only the projects it is turned on for (ADR 0074). Readiness belongs to
  the organisation, not to a person. Holding the whole audience back because one person's space lacks the
  connector would lock everyone out: `incomplete` refuses every new conversation, and a person who never
  conversed has no space to turn it on for yet. So the audience members whose space lacks the connector, and
  the number who have no space yet, are reported as warnings beside the status.

  The spaces, and the connectors turned on for them, are read in the platform scope (`in_platform_scope`):
  RLS shows a personal space to its owner alone (ADR 0134), so an administrator's request saw only their own
  and counted everyone else as having none. Only the ids are read there, and only for this organisation.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import wire

from ..db.models import (
    AssistantInstallation,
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
from .human_groups import groups_for_org
from .org_groups import table_groups_by_user

FORBIDDEN, APPROVAL = "forbidden", "approval"
#: How many people a warning names; the rest are counted.
NAMED = 5


async def closed_operations(
    session: AsyncSession, connector: OrgConnector, tool: dict[str, Any]
) -> list[str]:
    """The operations of the need that the organisation keeps closed to a conversation: `forbidden`, or
    `approval` for a `read` need. An operation the connector does not serve is `binding_problems`' to say."""
    rows = (
        await session.execute(
            select(ConnectorOperation.name, ConnectorOperation.policy).where(
                ConnectorOperation.connector_id == connector.id,
                ConnectorOperation.name.in_([str(o) for o in tool.get("operations") or []]),
            )
        )
    ).all()
    closed = {FORBIDDEN} | ({APPROVAL} if tool.get("access") == "read" else set())
    return sorted(name for name, policy in rows if policy in closed)


def closed_item(need: str, connector: OrgConnector, closed: list[str], access: str) -> AssistantReadinessItem:
    kept = "`forbidden`" if access != "read" else "`forbidden` or under `approval`"
    return AssistantReadinessItem(
        kind="need_closed",
        need=need,
        message=(
            f"`{connector.name}` keeps {', '.join(f'`{o}`' for o in closed)} {kept} (need `{need}`): "
            "the need offers no tool for them; open them in the connector's operations"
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


async def audience_spaces(
    session: AsyncSession, row: AssistantInstallation
) -> tuple[dict[str, tuple[User, str | None]], Organization]:
    """user id -> (the audience member, the id of their personal space or None), and the organisation."""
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
    return found, organisation


async def unreachable_item(
    session: AsyncSession,
    need: str,
    connector: OrgConnector,
    people: dict[str, tuple[User, str | None]],
) -> AssistantReadinessItem | None:
    """A warning when the need's `selected_projects` connector is not turned on for an audience member's
    personal space, or when some members have no space yet. `None`: every conversation reaches it."""
    if connector.availability != SELECTED_PROJECTS:
        return None
    async with in_platform_scope(session):  # rows of others' spaces follow their space's RLS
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
            "Their conversations get no tool from it: turn it on for each person's space, or make the "
            "connector available to all projects"
        ),
        fix_by="org_admin",
        groups=[],
    )
