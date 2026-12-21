# SPDX-License-Identifier: Apache-2.0
"""My space: the caller's own space in an organisation, and everything that runs in their name (ADR 0348 §1
and §8, S105-07).

Every route is the caller's own: there is no route to read another person's space. An organisation the caller
is not a member of is a 404, and another person's row answers like an unknown one. The space's cost report is
`getMySpaceCosts`, in `routers/costs.py` with the other reports."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Response, status
from sqlalchemy import select

from ..db.models import WorkItem
from ..deps import Db, Me, Pagination
from ..errors import not_found
from ..keyset import keyset_page, position_page
from ..schemas import WorkItemPage
from ..schemas.spaces import (
    AUTOMATION_ID,
    MySpace,
    SpaceAutomation,
    SpaceAutomationKind,
    SpaceAutomationPage,
    SpaceAutomationState,
)
from ..services import space_automations as service
from ..services import work_item_dtos

router = APIRouter(tags=["spaces"])

SPACE = "/orgs/{org}/me/space"
AutomationId = Annotated[str, Path(pattern=AUTOMATION_ID)]


@router.get(SPACE, response_model=MySpace, operation_id="getMySpace")
async def get_my_space(org: str, session: Db, principal: Me) -> MySpace:
    """The caller's space: its state, this month's spend against the cap, what it holds and its policy."""
    space = await service.space_of(session, principal, org)
    return await service.my_space(session, principal, space)


@router.get(f"{SPACE}/automations", response_model=SpaceAutomationPage, operation_id="listMySpaceAutomations")
async def list_my_space_automations(
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    kind: Annotated[SpaceAutomationKind | None, Query()] = None,
    state: Annotated[SpaceAutomationState | None, Query()] = None,
) -> SpaceAutomationPage:
    """What runs in the caller's name, newest first, one page at a time; `kind` and `state` keep some."""
    space = await service.space_of(session, principal, org)
    rows = [
        row
        for row in (await service.automations_of(session, space)).automations
        if (kind is None or row.kind == kind) and (state is None or row.state == state)
    ]
    window, meta = position_page(rows, page)
    return SpaceAutomationPage(items=window, meta=meta)


@router.post(
    f"{SPACE}/automations/{{automation_id}}/pause",
    response_model=SpaceAutomation,
    operation_id="pauseMySpaceAutomation",
)
async def pause_my_space_automation(
    org: str, automation_id: AutomationId, session: Db, principal: Me
) -> SpaceAutomation:
    space = await service.space_of(session, principal, org)
    return await service.pause(session, principal, space, automation_id)


@router.post(
    f"{SPACE}/automations/{{automation_id}}/resume",
    response_model=SpaceAutomation,
    operation_id="resumeMySpaceAutomation",
)
async def resume_my_space_automation(
    org: str, automation_id: AutomationId, session: Db, principal: Me
) -> SpaceAutomation:
    space = await service.space_of(session, principal, org)
    return await service.resume(session, principal, space, automation_id)


@router.delete(
    f"{SPACE}/automations/{{automation_id}}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteMySpaceAutomation",
)
async def delete_my_space_automation(
    org: str, automation_id: AutomationId, session: Db, principal: Me
) -> Response:
    space = await service.space_of(session, principal, org)
    await service.delete(session, principal, space, automation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(f"{SPACE}/runs", response_model=WorkItemPage, operation_id="listMySpaceRuns")
async def list_my_space_runs(
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    open: Annotated[bool | None, Query()] = None,
    automation: Annotated[str | None, Query(pattern=AUTOMATION_ID)] = None,
) -> WorkItemPage:
    """The space's work items, newest first, whatever started them; `open` keeps the open or the ended ones,
    `automation` the runs of one row of `listMySpaceAutomations` (404 for a row that is not the caller's)."""
    space = await service.space_of(session, principal, org)
    query = select(WorkItem).where(WorkItem.project_id == space.project.id)
    if open is not None:
        query = query.where(WorkItem.closed_at.is_(None) if open else WorkItem.closed_at.is_not(None))
    if automation is not None:
        listed = await service.automations_of(session, space)
        if all(row.id != automation for row in listed.automations):
            raise not_found("Automation", automation)
        query = query.where(WorkItem.id.in_([item.id for item in listed.runs.of(automation)] or [""]))
    window, meta = await keyset_page(
        session, query, sort=WorkItem.created_at, tiebreak=WorkItem.id, page=page
    )
    items: list[Any] = list(await work_item_dtos(session, window, space.project)) if window else []
    return WorkItemPage(items=items, meta=meta)
