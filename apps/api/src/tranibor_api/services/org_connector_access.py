# SPDX-License-Identifier: Apache-2.0
"""Who may administer the organisation's connectors, shared by the connector routers (ADR 0099)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..errors import forbidden
from ..rbac import Permission, Principal
from .human_groups import groups_for_org


def require_connector_admin(principal: Principal, org: str) -> None:
    """Declare a connector, open an operation, choose its groups: deciding what the organisation
    opens to its projects. The organisation's administrator only."""
    if not principal.can(Permission.TOOLS_GRANT, org):
        raise forbidden(f"the connectors of {org} and their operations are decided by its administrator")


def may_read(principal: Principal, org: str) -> bool:
    """Who lists the organisation's connectors and reads one (`listOrgConnectors`, `getOrgConnector`)."""
    return principal.can(Permission.PROJECT_READ, org)


def may_use(user_groups: Iterable[Any] | None, person: frozenset[str] | None) -> bool:
    """Whether the person a run or a discussion acts for may use a connector's tools (ADR 0279). An empty
    `user_groups` is everyone, as before; a non-empty one needs a member, and nobody (`None`: no person
    behind the run, or one outside the organisation) is not one: it fails closed."""
    wanted = {str(g) for g in (user_groups or [])}
    return not wanted or bool(person and person & wanted)


def may_manage(principal: Principal, org: str, manager_groups: Iterable[Any] | None) -> bool:
    """The organisation's administrator, or a member of one of the connector's `manager_groups` (ADR 0279):
    its configuration, its secrets, its description and its discovery."""
    if principal.can(Permission.TOOLS_GRANT, org):
        return True
    wanted = {str(g) for g in (manager_groups or [])}
    return bool(wanted & groups_for_org(principal.groups, org))


def require_connector_manager(principal: Principal, org: str, manager_groups: Iterable[Any] | None) -> None:
    """The administrator, or a member of the connector's manager groups; anyone else is refused."""
    if not may_manage(principal, org, manager_groups):
        raise forbidden(
            f"this connector of {org} is configured by its administrator or by the groups it names"
        )
