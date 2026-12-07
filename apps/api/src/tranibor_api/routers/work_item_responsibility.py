# SPDX-License-Identifier: Apache-2.0
"""A work item's responsible person: take charge, hand over, accept, refuse, release (ADR 0247 §4, S89-76)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body
from sqlalchemy import select

from ..db.models import Organization, Project, User, WorkItem, WorkItemResponsibility
from ..deps import Db, Me, Pagination
from ..errors import conflict, forbidden, not_found
from ..keyset import keyset_page
from ..knowledge.marked import readable, require_readable
from ..rbac import Permission
from ..schemas import WorkItemDto
from ..schemas.responsibility import (
    ResponsibilityPerson,
    WorkItemOffer,
    WorkItemResponsibilityChange,
    WorkItemResponsibilityPage,
    WorkItemResponsibilityReason,
)
from ..services import responsibility, work_item_dto

router = APIRouter(tags=["work-items"])


async def _load(session: Db, item_id: str, principal: Me) -> tuple[WorkItem, Project, str]:
    """The work item, its project and its organisation's slug; a work item the caller may not read does not
    exist for them (ADR 0114), and reading the project is the least a gesture asks."""
    item = await session.get(WorkItem, item_id)
    if item is None:
        # A tracker key is unique per project only: it names an item when exactly one the caller reads
        # carries it, and a gesture never picks between two projects' `#12` (409 `ambiguous_key`).
        rows = (
            (
                await session.execute(
                    select(WorkItem, Project, Organization.slug)
                    .join(Project, Project.id == WorkItem.project_id)
                    .join(Organization, Organization.id == Project.org_id)
                    .where(WorkItem.tracker_key == item_id)
                    .order_by(Project.slug)
                )
            )
            .tuples()
            .all()
        )
        found = [
            (row, row_project, org_slug)
            for row, row_project, org_slug in rows
            if principal.can(Permission.PROJECT_READ, org_slug, row_project.slug)
            and await readable(session, principal, row, row_project.org_id)
        ]
        if len(found) > 1:
            slugs = ", ".join(row_project.slug for _, row_project, _ in found)
            raise conflict(
                f"`{item_id}` names a work item in several projects ({slugs}): use the work item's id",
                extra={
                    "code": "ambiguous_key",
                    "projects": [row_project.slug for _, row_project, _ in found],
                },
            )
        item = found[0][0] if found else None
    if item is None:
        raise not_found("Work item", item_id)
    project = await session.get(Project, item.project_id)
    organisation = await session.get(Organization, project.org_id) if project else None
    if project is None or organisation is None:
        raise not_found("Project", item.project_id)
    await require_readable(session, principal, item, project.org_id)
    if not principal.can(Permission.PROJECT_READ, organisation.slug, project.slug):
        raise forbidden()
    return item, project, organisation.slug


async def _answer(session: Db, item: WorkItem, project: Project) -> WorkItemDto:
    """The work item and its holder, with whether the holder still may hold it (ADR 0247 §3)."""
    dto = await work_item_dto(session, item, project)
    if dto.responsible is not None:
        condition = await responsibility.why_not_hold(session, project, item, dto.responsible.user_id)
        dto.responsible.can_hold = condition is None
    return dto


@router.post("/work-items/{id}/responsible/claim", response_model=WorkItemDto, operation_id="claimWorkItem")
async def claim_work_item(id: str, session: Db, principal: Me) -> WorkItemDto:
    item, project, _ = await _load(session, id, principal)
    await responsibility.claim(session, principal, project, item)
    return await _answer(session, item, project)


@router.post("/work-items/{id}/responsible/offer", response_model=WorkItemDto, operation_id="offerWorkItem")
async def offer_work_item(id: str, body: WorkItemOffer, session: Db, principal: Me) -> WorkItemDto:
    item, project, org_slug = await _load(session, id, principal)
    await responsibility.offer(session, principal, project, org_slug, item, to=body.to, reason=body.reason)
    return await _answer(session, item, project)


@router.post("/work-items/{id}/responsible/accept", response_model=WorkItemDto, operation_id="acceptWorkItem")
async def accept_work_item(id: str, session: Db, principal: Me) -> WorkItemDto:
    item, project, _ = await _load(session, id, principal)
    await responsibility.accept(session, principal, project, item)
    return await _answer(session, item, project)


@router.post("/work-items/{id}/responsible/refuse", response_model=WorkItemDto, operation_id="refuseWorkItem")
async def refuse_work_item(
    id: str,
    session: Db,
    principal: Me,
    body: Annotated[WorkItemResponsibilityReason | None, Body()] = None,
) -> WorkItemDto:
    item, project, _ = await _load(session, id, principal)
    await responsibility.refuse(session, principal, project, item, body.reason if body else None)
    return await _answer(session, item, project)


@router.post(
    "/work-items/{id}/responsible/release", response_model=WorkItemDto, operation_id="releaseWorkItem"
)
async def release_work_item(
    id: str,
    session: Db,
    principal: Me,
    body: Annotated[WorkItemResponsibilityReason | None, Body()] = None,
) -> WorkItemDto:
    item, project, org_slug = await _load(session, id, principal)
    await responsibility.release(session, principal, project, org_slug, item, body.reason if body else None)
    return await _answer(session, item, project)


@router.get(
    "/work-items/{id}/responsibility",
    response_model=WorkItemResponsibilityPage,
    operation_id="listWorkItemResponsibility",
)
async def list_work_item_responsibility(
    id: str, session: Db, principal: Me, page: Pagination
) -> WorkItemResponsibilityPage:
    """One entry per change of holder, oldest first, one page at a time (ADR 0206)."""
    item, _, _ = await _load(session, id, principal)
    rows, meta = await keyset_page(
        session,
        select(WorkItemResponsibility).where(WorkItemResponsibility.work_item_id == item.id),
        sort=WorkItemResponsibility.at,
        tiebreak=WorkItemResponsibility.id,
        page=page,
        descending=False,
    )
    ids = {
        user_id
        for row in rows
        for user_id in (row.from_user_id, row.to_user_id, row.by_user_id)
        if user_id is not None
    }
    known = {
        str(user_id): (email, name)
        for user_id, email, name in (
            await session.execute(select(User.id, User.email, User.display_name).where(User.id.in_(ids)))
            if ids
            else []
        )
    }

    def who(user_id: str | None) -> ResponsibilityPerson | None:
        if user_id is None:
            return None
        email, name = known.get(user_id, (None, None))
        return ResponsibilityPerson(user_id=user_id, email=email, display_name=name)

    return WorkItemResponsibilityPage(
        items=[
            WorkItemResponsibilityChange(
                id=row.id,
                work_item_id=row.work_item_id,
                from_=who(row.from_user_id),
                to=who(row.to_user_id),
                state=row.state,
                gesture=row.gesture,
                source=row.source,
                reason=row.reason,
                by=who(row.by_user_id),
                via=row.via,
                at=row.at,
            )
            for row in rows
        ],
        meta=meta,
    )
