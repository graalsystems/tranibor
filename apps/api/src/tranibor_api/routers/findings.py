# SPDX-License-Identifier: Apache-2.0
"""Findings: list and triage (ticket, duplicate, ignored, agent-ready, false positive)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import or_, select
from tranibor_contracts import EventType
from tranibor_core.temporal_connection import organisation_scope

from ..audit import record
from ..db.models import Finding, Project, WorkItem
from ..deps import Db, Me, Pagination, ProjectCtx, resolve_project
from ..errors import forbidden, not_found
from ..keyset import keyset_page
from ..knowledge.marked import readable_ids
from ..rbac import Permission
from ..schemas import FindingAction, FindingDto, FindingPage
from ..services import persist_event
from ..services.finding_access import readable_finding
from ..services.finding_types import titles_for
from ..services.usage_activity import record_activity
from ..temporal import (
    findings_id,
    former_findings_id,
    get_temporal,
    interpreter_of,
    workflow_of_project,
)

router = APIRouter(tags=["findings"])


async def _dto(
    session: Db, row: Finding, project_slug: str, titles: dict[tuple[str, str], str | None] | None = None
) -> FindingDto:
    origin = await session.get(WorkItem, row.origin_work_item_id) if row.origin_work_item_id else None
    if titles is None:
        titles = await titles_for(session, {origin.id: origin} if origin else {}, _pairs([row]))
    created = await session.get(WorkItem, row.created_work_item_id) if row.created_work_item_id else None
    return FindingDto(
        id=row.id,
        project_slug=project_slug,
        origin_work_item_key=origin.tracker_key if origin else None,
        origin_run_id=row.origin_run_id,
        title=row.title,
        type=row.type,
        type_title=titles.get((row.origin_work_item_id or "", row.type)),
        severity=row.severity,
        evidence=row.evidence,
        suggested_fix=row.suggested_fix,
        estimate=row.estimate,
        status=row.status,
        created_work_item_key=created.tracker_key if created else None,
        duplicate_of=row.duplicate_of,
        occurrences=row.occurrences,
        relevant=row.relevant,
        created_at=row.created_at,
        imported=row.imported,
    )


def _pairs(rows: list[Finding]) -> list[tuple[str, str]]:
    return [(row.origin_work_item_id, row.type) for row in rows if row.origin_work_item_id]


async def _hidden_origins(session: Db, ctx: Any) -> list[str]:
    """The ids of the marked work items, origins of this project's findings, the caller does not read."""
    origins = select(Finding.origin_work_item_id).where(
        Finding.project_id == ctx.id, Finding.origin_work_item_id.is_not(None)
    )
    rows = (
        await session.execute(
            select(WorkItem.id, WorkItem.restricted_knowledge).where(WorkItem.id.in_(origins))
        )
    ).all()
    marked = [str(row[0]) for row in rows if row[1]]
    if not marked:
        return []
    items = (await session.execute(select(WorkItem).where(WorkItem.id.in_(marked)))).scalars().all()
    seen = await readable_ids(session, ctx.principal, items, ctx.project.org_id)
    return [item.id for item in items if item.id not in seen]


@router.get("/projects/{id}/findings", response_model=FindingPage, operation_id="listFindings")
async def list_findings(
    ctx: ProjectCtx,
    session: Db,
    page: Pagination,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    severity: Annotated[str | None, Query()] = None,
) -> FindingPage:
    query = select(Finding).where(Finding.project_id == ctx.id)
    if status_filter:
        query = query.where(Finding.status == status_filter)
    if severity:
        query = query.where(Finding.severity == severity)
    # A finding of a marked work item is the run's content: only that work item's readers see it (ADR 0114).
    # The reading rule needs the person's grants, so it is decided on the marked origins only — never on
    # every finding — and the ones this caller may not read are left out in SQL, before the page is cut.
    hidden = await _hidden_origins(session, ctx)
    if hidden:
        query = query.where(
            or_(Finding.origin_work_item_id.is_(None), Finding.origin_work_item_id.not_in(hidden))
        )
    window, meta = await keyset_page(session, query, sort=Finding.created_at, tiebreak=Finding.id, page=page)
    # The work items the page names, its findings' origins and the ones they created, in one query: `_dto`
    # then finds them in the session, not one query per finding (#2285). The title a workflow gives a
    # type: one workflow load per version, not one per finding (ADR 0217).
    named = {r.origin_work_item_id for r in window if r.origin_work_item_id} | {
        r.created_work_item_id for r in window if r.created_work_item_id
    }
    loaded = (await session.execute(select(WorkItem).where(WorkItem.id.in_(named)))).scalars().all()
    origins = {item.id: item for item in loaded}
    titles = await titles_for(session, origins, _pairs(list(window)))
    return FindingPage(items=[await _dto(session, row, ctx.slug, titles) for row in window], meta=meta)


@router.post("/findings/{id}/actions", response_model=FindingDto, operation_id="postFindingAction")
async def act(id: str, body: FindingAction, session: Db, principal: Me) -> FindingDto:
    """Human triage: create the ticket, mark as duplicate, ignore, make agent-ready."""
    row = await session.get(Finding, id)
    if row is None:
        raise not_found("Finding", id)
    project = await session.get(Project, row.project_id)
    if project is None:
        raise not_found("Project", row.project_id)
    _, org_slug = await resolve_project(session, project.id)
    if not principal.can(Permission.FINDING_TRIAGE, org_slug, project.slug):
        raise forbidden()
    if not await readable_finding(session, principal, row, project.org_id):
        raise not_found("Finding", id)

    if body.action == "create_ticket":
        triage = await workflow_of_project(
            findings_id(org_slug, project.slug), former_findings_id(project.slug), project
        )
        with organisation_scope(project.org_id):
            await get_temporal().signal_or_start(
                "FindingsTriage",
                triage,
                "create_ticket",
                {"finding_id": row.id, "by": principal.email},
                {"project_slug": project.slug},
            )
        row.status = "created"
    elif body.action == "mark_duplicate":
        row.status = "duplicate"
        row.duplicate_of = body.duplicate_of
    elif body.action == "dismiss":
        row.status = "dismissed"
        row.relevant = False
    elif body.action == "agent_ready":
        item = await session.get(WorkItem, row.created_work_item_id) if row.created_work_item_id else None
        if item is None:
            raise not_found("Work item created for this finding", row.id)
        workflow_id = await interpreter_of(item, project, org_slug)
        with organisation_scope(project.org_id):
            await get_temporal().start_interpreter(
                workflow_id,
                {
                    "project_id": project.id,
                    "project_slug": project.slug,
                    "work_item_id": item.id,
                    "tracker_key": item.tracker_key,
                },
            )
        item.temporal_wf_id = workflow_id
        await record_activity(session, project.org_id, principal.user_id)  # work started by a person
    elif body.action == "mark_relevant":
        row.relevant = True
    elif body.action == "mark_false_positive":
        row.relevant = False

    await persist_event(
        session,
        EventType.FINDING_DISMISSED if row.status == "dismissed" else EventType.FINDING_CREATED,
        project_id=project.id,
        project_slug=project.slug,
        subject=row.id,
        finding_id=row.id,
        action=body.action,
        by=principal.email,
    )
    await record(
        session,
        principal,
        f"finding.{body.action}",
        org_id=project.org_id,
        target_type="finding",
        target_id=row.id,
    )
    return await _dto(session, row, project.slug)
