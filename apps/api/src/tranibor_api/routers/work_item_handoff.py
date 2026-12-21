# SPDX-License-Identifier: Apache-2.0
"""A work item's handoff: what a person needs to take it over in a code session (ADR 0344 §8, S104-03)."""

from __future__ import annotations

from fastapi import APIRouter

from ..deps import Db, Me, resolve_project
from ..errors import forbidden, not_found
from ..object_store import object_store
from ..rbac import Permission
from ..schemas.work_item_handoff import WorkItemHandoff
from ..services.work_item_access import load
from ..services.work_item_handoff import handoff_of

router = APIRouter(tags=["work-items"])


@router.get("/work-items/{id}/handoff", response_model=WorkItemHandoff, operation_id="getWorkItemHandoff")
async def get_work_item_handoff(id: str, session: Db, principal: Me) -> WorkItemHandoff:
    """The item's state and fields, its repository and branch, the specification, the last run's recap, the
    gates that refused it, the tail of the CI log, a pending question, who holds it and the last run. A read:
    it opens nothing. `item:control` on the item's project; another organisation's item does not exist."""
    item, project = await load(session, id, principal)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.PROJECT_READ, org_slug, project.slug):
        raise not_found("Work item", id)
    if not principal.can(Permission.ITEM_CONTROL, org_slug, project.slug):
        raise forbidden("taking a work item over needs at least the developer role")
    return await handoff_of(session, object_store(), item, project)
