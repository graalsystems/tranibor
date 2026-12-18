# SPDX-License-Identifier: Apache-2.0
"""An administrator grants a service connector's reads to named members' automations (ADR 0334 §10, S102-09):
the administrators' list, grant and revocation."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Response, status

from ..deps import Db, Me
from ..rbac import Permission
from ..schemas.automation_grants import AutomationGrant, AutomationGrantCreate, AutomationGrantList
from ..services import automation_grants as service
from ..services.org_connector_access import require_connector_admin
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["assistants"])

GrantId = Annotated[str, Path(min_length=1, max_length=36)]


@router.get(
    "/orgs/{org}/automation-grants", response_model=AutomationGrantList, operation_id="listAutomationGrants"
)
async def list_automation_grants(org: str, session: Db, principal: Me) -> AutomationGrantList:
    """Administrators only: every grant, its state, and the connectors whose reads can be granted."""
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    return await service.admin_view(
        session, organisation, can_change=principal.can(Permission.TOOLS_GRANT, org)
    )


@router.post(
    "/orgs/{org}/automation-grants",
    response_model=AutomationGrant,
    status_code=status.HTTP_201_CREATED,
    operation_id="createAutomationGrant",
)
async def create_automation_grant(
    org: str, body: AutomationGrantCreate, session: Db, principal: Me
) -> AutomationGrant:
    """Grants read operations of a connector in its own identity to members' and groups' recipes, with
    optional argument constraints and an expiry at most a year away. 422 with `code`: `not_grantable`,
    `unknown_operation`, `write_not_grantable`, `operation_repeated`, `grant_constraint_invalid`,
    `unknown_member`, `nobody_granted`, `grant_expiry`."""
    require_connector_admin(principal, org)
    return await service.grant(session, principal, await organisation_by_slug(session, org), body)


@router.delete(
    "/orgs/{org}/automation-grants/{grant_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="revokeAutomationGrant",
)
async def revoke_automation_grant(org: str, grant_id: GrantId, session: Db, principal: Me) -> Response:
    """Revokes a grant (idempotent): the next call it allowed is refused `not_granted`."""
    require_connector_admin(principal, org)
    await service.revoke(session, principal, await organisation_by_slug(session, org), grant_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
