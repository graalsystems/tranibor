# SPDX-License-Identifier: Apache-2.0
"""The organisation's policy for its members' spaces (ADR 0348 §6, S105-05), and what its administrator sees
of them (§7, S105-06).

Every route here is the organisation's administrator's (403 otherwise), as the contract says: a member reads
what applies to them in their space's own summary (`MySpace.policy`, S105-07), never the organisation's
setting.
The administrator is the role that sets the organisation's other policies for every member (its policy
ceiling, its security, its outbound proxy); no narrower permission governs what every member may spend.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from tranibor_contracts import Role
from tranibor_core.network import validate_pattern

from ..audit import record
from ..deps import Db, Me, Pagination
from ..errors import forbidden, unprocessable
from ..schemas.spaces import OrgSpacePage, SpacePolicy
from ..services import org_spaces, space_policy
from ..services.definitions import ceiling_of
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["spaces"])


def _require_admin(principal: Me, org: str, gesture: str) -> None:
    if principal.org_roles.get(org) != Role.ORG_ADMIN:
        raise forbidden(f"{gesture} of {org} takes being its org_admin")


@router.get("/orgs/{org}/space-policy", response_model=SpacePolicy, operation_id="getSpacePolicy")
async def get_space_policy(org: str, session: Db, principal: Me) -> SpacePolicy:
    """The policy of the organisation's spaces; its defaults when it never set one."""
    _require_admin(principal, org, "reading the space policy")
    organisation = await organisation_by_slug(session, org)
    return await space_policy.policy_of(session, organisation.id)


@router.put("/orgs/{org}/space-policy", response_model=SpacePolicy, operation_id="putSpacePolicy")
async def put_space_policy(org: str, body: SpacePolicy, session: Db, principal: Me) -> SpacePolicy:
    """Replace the policy whole (an absent field takes its default) and derive it into every space's own
    policy at once. A host the organisation's network ceiling does not allow is refused (422
    `outside_ceiling`). Audited as `space_policy.update`."""
    _require_admin(principal, org, "setting the space policy")
    organisation = await organisation_by_slug(session, org)
    for field in ("allow_domains", "deny_domains"):
        for index, host in enumerate(getattr(body.network, field)):
            try:
                validate_pattern(host)
            except ValueError as error:
                raise unprocessable(
                    f"`{host}` is not a host pattern",
                    [{"loc": ["body", "network", field, index], "msg": str(error)}],
                ) from error
    outside = space_policy.outside_ceiling(body.network, ceiling_of(organisation))
    if outside:
        raise unprocessable(
            "the spaces' network goes beyond the organisation's ceiling: " + "; ".join(outside),
            [
                {"loc": ["body", "network", "allow_domains"], "msg": m, "code": "outside_ceiling"}
                for m in outside
            ],
            extra={"code": "outside_ceiling"},
        )
    derived = await space_policy.put(session, organisation.id, body, principal.email)
    await record(
        session,
        principal,
        "space_policy.update",
        org_id=organisation.id,
        target_type="organization",
        target_id=organisation.id,
        spaces_derived=derived,
        **body.model_dump(mode="json"),
    )
    return body


@router.get("/orgs/{org}/spaces", response_model=OrgSpacePage, operation_id="listOrgSpaces")
async def list_org_spaces(
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    state: Annotated[str | None, Query(pattern="^(active|frozen)$")] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> OrgSpacePage:
    """Every member's space as counts, the reader's own with its amount too, ordered by e-mail then id (ADR
    0348 §7, S105-06; ADR 0344 §9). The organisation's administrator's, as the contract says: the same role
    that sets the policy the caps come from. Read in the platform scope and reduced to aggregates
    (`services.org_spaces`)."""
    _require_admin(principal, org, "listing the spaces")
    organisation = await organisation_by_slug(session, org)
    return await org_spaces.list_spaces(
        session, organisation.id, page, reader=principal.user_id, state=state, q=q
    )
