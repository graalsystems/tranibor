# SPDX-License-Identifier: Apache-2.0
"""`GET /orgs/{org}/adoption`: the organisation's use of the platform, as totals only."""

from __future__ import annotations

from fastapi import APIRouter

from ..deps import Db, Me
from ..errors import forbidden
from ..rbac import Permission
from ..schemas.adoption import Adoption
from ..services.adoption import adoption
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["costs"])


@router.get("/orgs/{org}/adoption", response_model=Adoption, operation_id="getOrgAdoption")
async def org_adoption(org: str, session: Db, principal: Me) -> Adoption:
    """How many people use the platform and come back, what they rated, made and decided: totals per day,
    week and month. No person is named or ranked; a figure about fewer than five people is withheld.
    `audit:read`."""
    if not principal.can(Permission.AUDIT_READ, org):
        raise forbidden("the organisation's usage is read by owners and administrators")
    return await adoption(await organisation_by_slug(session, org))
