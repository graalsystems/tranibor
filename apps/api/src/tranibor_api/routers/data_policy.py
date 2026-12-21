# SPDX-License-Identifier: Apache-2.0
"""An organisation's data policy (ADR 0351, S106-12): stored and served. Nothing here enforces it.

Every member reads it; `model:catalogue:manage` writes it, whole.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ..audit import record
from ..deps import Db, Me
from ..errors import forbidden, unprocessable
from ..rbac import Permission
from ..schemas.definitions import DataPolicy
from ..services import data_policy as service
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["models"])


@router.get("/orgs/{org}/data-policy", response_model=DataPolicy, operation_id="getDataPolicy")
async def get_policy(org: str, session: Db, principal: Me) -> dict[str, Any]:
    if not principal.can(Permission.PROJECT_READ, org):
        raise forbidden(f"reading the data policy of {org} requires being a member of it")
    return service.load_policy(await organisation_by_slug(session, org))


@router.put("/orgs/{org}/data-policy", response_model=DataPolicy, operation_id="putDataPolicy")
async def put_policy(org: str, body: DataPolicy, session: Db, principal: Me) -> dict[str, Any]:
    if not principal.can(Permission.MODEL_CATALOGUE_MANAGE, org):
        raise forbidden(f"the data policy of {org} is decided by its administrator")
    organisation = await organisation_by_slug(session, org)
    policy = body.model_dump()
    faults = service.problems(policy)
    if faults:
        raise unprocessable(
            "the data policy is refused: " + " ".join(faults),
            [{"loc": ["body", fault.split(":", 1)[0]], "msg": fault} for fault in faults],
        )
    before = service.load_policy(organisation)
    service.save_policy(organisation, policy)
    await record(
        session,
        principal,
        "models.data_policy.set",
        org_id=organisation.id,
        target_type="organisation",
        target_id=organisation.id,
        mode_before=before["mode"],
        mode=policy["mode"],
        default_class_before=before["default_class"],
        default_class=policy["default_class"],
        rules_changed=before["rules"] != policy["rules"],
    )
    return service.load_policy(organisation)
