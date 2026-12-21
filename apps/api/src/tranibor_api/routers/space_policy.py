# SPDX-License-Identifier: Apache-2.0
"""The organisation's policy for its members' spaces (ADR 0348 §6, S105-05).

Both routes are the organisation's administrator's (403 otherwise), as the contract says: a member reads what
applies to them in their space's own summary (`MySpace.policy`, S105-07), never the organisation's setting.
The administrator is the role that sets the organisation's other policies for every member (its policy
ceiling, its security, its outbound proxy); no narrower permission governs what every member may spend.
"""

from __future__ import annotations

from fastapi import APIRouter
from tranibor_contracts import Role
from tranibor_core.network import validate_pattern

from ..audit import record
from ..deps import Db, Me
from ..errors import forbidden, unprocessable
from ..schemas.spaces import SpacePolicy
from ..services import space_policy
from ..services.definitions import ceiling_of
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["spaces"])


def _require_admin(principal: Me, org: str, gesture: str) -> None:
    if principal.org_roles.get(org) != Role.ORG_ADMIN:
        raise forbidden(f"{gesture} the space policy of {org} takes being its org_admin")


@router.get("/orgs/{org}/space-policy", response_model=SpacePolicy, operation_id="getSpacePolicy")
async def get_space_policy(org: str, session: Db, principal: Me) -> SpacePolicy:
    """The policy of the organisation's spaces; its defaults when it never set one."""
    _require_admin(principal, org, "reading")
    organisation = await organisation_by_slug(session, org)
    return await space_policy.policy_of(session, organisation.id)


@router.put("/orgs/{org}/space-policy", response_model=SpacePolicy, operation_id="putSpacePolicy")
async def put_space_policy(org: str, body: SpacePolicy, session: Db, principal: Me) -> SpacePolicy:
    """Replace the policy whole (an absent field takes its default) and derive it into every space's own
    policy at once. A host the organisation's network ceiling does not allow is refused (422
    `outside_ceiling`). Audited as `space_policy.update`."""
    _require_admin(principal, org, "setting")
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
