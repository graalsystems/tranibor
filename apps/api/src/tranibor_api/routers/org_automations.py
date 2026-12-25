# SPDX-License-Identifier: Apache-2.0
"""An organisation's administrator lists the scheduled automations of its members and suspends or resumes one
(ADR 0356 §4, S108-03): `tools:grant`, as the grants of automations and the offers of tools."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from ..deps import Db, Me, Pagination
from ..errors import forbidden
from ..rbac import Permission
from ..schemas.org_automations import OrgAutomation, OrgAutomationPage, OrgAutomationSuspend
from ..services import org_automations as service
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["assistants"])

ArtifactId = Annotated[str, Path(min_length=1, max_length=36)]


def _require_admin(principal: Me, org: str) -> None:
    if not principal.can(Permission.TOOLS_GRANT, org):
        raise forbidden(f"the scheduled automations of {org} are seen by its administrators")


@router.get("/orgs/{org}/automations", response_model=OrgAutomationPage, operation_id="listOrgAutomations")
async def list_org_automations(org: str, session: Db, principal: Me, page: Pagination) -> OrgAutomationPage:
    """Administrators only: every scheduled automation, its state and the operations it names; never a name,
    a title, a script, a parameter or a figure."""
    _require_admin(principal, org)
    return await service.listing(session, await organisation_by_slug(session, org), page)


@router.post(
    "/orgs/{org}/automations/{artifact_id}/suspend",
    response_model=OrgAutomation,
    operation_id="suspendOrgAutomation",
)
async def suspend_org_automation(
    org: str, artifact_id: ArtifactId, body: OrgAutomationSuspend, session: Db, principal: Me
) -> OrgAutomation:
    """Suspends a member's scheduled automation, saying why (idempotent); its owner is told in person."""
    _require_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    return await service.suspend(session, principal, organisation, artifact_id, body.reason)


@router.post(
    "/orgs/{org}/automations/{artifact_id}/resume",
    response_model=OrgAutomation,
    operation_id="resumeOrgAutomation",
)
async def resume_org_automation(
    org: str, artifact_id: ArtifactId, session: Db, principal: Me
) -> OrgAutomation:
    """Lifts a suspension (idempotent): the schedule goes on from its next window, nothing caught up."""
    _require_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    return await service.resume(session, principal, organisation, artifact_id)
