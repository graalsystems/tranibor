# SPDX-License-Identifier: Apache-2.0
"""My work: the work items the caller holds or is offered, across their projects (ADR 0247 §11, S89-80)."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import APIRouter
from sqlalchemy import select

from ..db.models import Organization, Project, WorkItem
from ..deps import Db, Me, Pagination
from ..keyset import keyset_page
from ..knowledge.marked import readable_ids
from ..rbac import Permission, Principal
from ..schemas import WorkItemDto, WorkItemPage
from ..services import work_item_dtos
from ..services.spaces import capabilities, owner_of

router = APIRouter(tags=["work-items"])


def may_still_hold(principal: Principal, project: Project, org_slug: str) -> bool:
    """ADR 0247 §3 for the caller themself, from the roles they carry now: a member who holds `item:control`
    in the project, and the owner of a personal space. (Reading the item is checked apart, by base.)"""
    # No role in the project means no permission at all, so `item:control` covers a member who left.
    if not principal.can(Permission.ITEM_CONTROL, org_slug, project.slug):
        return False
    return capabilities(project).members or owner_of(project) == principal.user_id


@router.get("/me/work-items", response_model=WorkItemPage, operation_id="listMyWorkItems")
async def list_my_work_items(session: Db, principal: Me, page: Pagination) -> WorkItemPage:
    """What the caller accepted and what is offered to them, the latest change first, one page at a time
    (ADR 0206). An item whose holder may no longer hold it (a role lowered, a base marked that they do not
    read), a closed item and an item of a project they left are not listed: the page is filled from those
    that stay, so a short page never means the list ends (`meta.has_more` does)."""

    async def keep(items: list[WorkItem]) -> list[WorkItem]:
        projects = {
            project.id: (project, org_slug)
            for project, org_slug in (
                await session.execute(
                    select(Project, Organization.slug)
                    .join(Organization, Organization.id == Project.org_id)
                    .where(Project.id.in_({item.project_id for item in items}))
                )
            ).tuples()
        }
        holdable = [
            item
            for item in items
            if item.project_id in projects
            and may_still_hold(principal, projects[item.project_id][0], projects[item.project_id][1])
        ]
        by_org: dict[str, list[WorkItem]] = defaultdict(list)
        for item in holdable:
            by_org[projects[item.project_id][0].org_id].append(item)
        seen: set[str] = set()
        for org_id, group in by_org.items():
            seen |= await readable_ids(session, principal, group, org_id)
        return [item for item in holdable if item.id in seen]

    window, meta = await keyset_page(
        session,
        select(WorkItem).where(
            WorkItem.responsible_user_id == principal.user_id, WorkItem.closed_at.is_(None)
        ),
        sort=WorkItem.responsible_since,
        tiebreak=WorkItem.id,
        page=page,
        keep=keep,
    )
    by_project: dict[str, list[WorkItem]] = defaultdict(list)
    for item in window:
        by_project[item.project_id].append(item)
    dtos: dict[str, WorkItemDto] = {}
    for project_id, group in by_project.items():
        project = await session.get(Project, project_id)
        assert project is not None  # `keep` read it
        for item, dto in zip(group, await work_item_dtos(session, group, project), strict=True):
            if dto.responsible is not None:
                dto.responsible.can_hold = True
            dtos[item.id] = dto
    ordered: list[Any] = [dtos[item.id] for item in window]
    return WorkItemPage(items=ordered, meta=meta)
