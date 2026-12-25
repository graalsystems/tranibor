# SPDX-License-Identifier: Apache-2.0
"""The requests for a model (ADR 0384, S106-42): a member asks for one in a project, an administrator
approves it for the project or the organisation, or refuses it; the asker may take it back.

Asking takes the right that starts a run in the project. Deciding takes `model:catalogue:manage` and the
person's own session: it widens what a run may do (ADR 0154 §7)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..audit import record
from ..db.models import ModelCatalogueRow, Organization, Project
from ..db.models.gateway import ModelCatalogueGrantRow, ModelRequestRow
from ..decision_session import require_person_session
from ..deps import Db, Me, Pagination
from ..errors import ApiError, conflict, forbidden, not_found, unprocessable
from ..keyset import keyset_page
from ..rbac import Permission
from ..schemas import (
    ModelRequest,
    ModelRequestApprove,
    ModelRequestCreate,
    ModelRequestPage,
    ModelRequestRefuse,
    ModelRequestStatus,
)
from ..services import model_grants, spaces
from ..services import model_requests as service
from ..services.agent_access import project_in_org
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["models"])

RequestId = Annotated[str, Path(min_length=1, max_length=64)]


def _read(principal: Me, org: str) -> None:
    if not principal.can(Permission.PROJECT_READ, org):
        raise forbidden(f"the model catalogue of {org} is readable by its members only")


def _manage(principal: Me, org: str) -> None:
    if not principal.can(Permission.MODEL_CATALOGUE_MANAGE, org):
        raise forbidden(f"the requests for a model in {org} are decided by its administrator")


def _who(principal: Me) -> str:
    return principal.email or principal.user_id


def _dto(row: ModelRequestRow, entry: ModelCatalogueRow, project: str) -> ModelRequest:
    return ModelRequest.model_validate(
        {
            "id": row.id,
            "entry_id": row.entry_id,
            "model_name": entry.model_name,
            "display_name": entry.display_name or entry.model_name,
            "project": project,
            "requested_by": row.requested_by,
            "reason": row.reason,
            "status": row.status,
            "data_warning": row.data_warning,
            "created_at": row.created_at,
            "decided_by": row.decided_by,
            "decided_at": row.decided_at,
            "decision_reason": row.decision_reason,
            "decision_scope": row.decision_scope,
        }
    )


@router.get("/orgs/{org}/models/requests", response_model=ModelRequestPage, operation_id="listModelRequests")
async def list_model_requests(
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    status_: Annotated[ModelRequestStatus | None, Query(alias="status")] = None,
    project: Annotated[str | None, Query(max_length=100)] = None,
    mine: Annotated[bool, Query()] = False,
) -> ModelRequestPage:
    """The newest first. With `mine`, the caller's own, for every member; without it, every request of the
    organisation, for its administrator alone."""
    _read(principal, org)
    if not mine:
        _manage(principal, org)
    organisation = await organisation_by_slug(session, org)
    query = (
        select(ModelRequestRow, ModelCatalogueRow, Project.slug)
        .join(ModelCatalogueRow, ModelCatalogueRow.id == ModelRequestRow.entry_id)
        .join(Project, Project.id == ModelRequestRow.project_id)
        .where(ModelRequestRow.org_id == organisation.id)
    )
    if mine:
        query = query.where(func.lower(ModelRequestRow.requested_by) == _who(principal).lower())
    if status_ is not None:
        query = query.where(ModelRequestRow.status == status_)
    if project is not None:
        query = query.where(Project.slug == project)
    found, meta = await keyset_page(
        session, query, sort=ModelRequestRow.created_at, tiebreak=ModelRequestRow.id, page=page
    )
    return ModelRequestPage(items=[_dto(row, entry, slug) for row, entry, slug in found], meta=meta)


@router.post(
    "/orgs/{org}/models/requests",
    response_model=ModelRequest,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": ModelRequest, "description": "Already waiting"}},
    operation_id="createModelRequest",
)
async def create_model_request(
    org: str, body: ModelRequestCreate, response: Response, session: Db, principal: Me
) -> ModelRequest:
    """A member of a project asks for a model in it. Asking again for the same model and project answers
    with the request already waiting (200)."""
    _read(principal, org)
    organisation = await organisation_by_slug(session, org)
    project = await project_in_org(session, organisation, body.project)
    if not principal.can(Permission.PROJECT_READ, org, project.slug):
        raise not_found("Project", f"{org}/{body.project}")
    if not spaces.capabilities(project).project_grants:
        raise unprocessable(
            "a member's space cannot be granted a model: ask for it in a project",
            [{"loc": ["body", "project"], "msg": "a member's space"}],
        )
    if not principal.can(Permission.ITEM_CONTROL, org, project.slug):
        raise forbidden(f"asking for a model in {project.slug} is for those who may start a run there")
    entry = await _entry(session, organisation, body.entry_id)
    waiting = await service.pending_of(session, entry.id, project.id)
    if waiting is not None:
        response.status_code = status.HTTP_200_OK
        return _dto(waiting, entry, project.slug)
    granted = (
        await session.execute(
            select(ModelCatalogueGrantRow.id).where(
                ModelCatalogueGrantRow.entry_id == entry.id,
                ModelCatalogueGrantRow.project_id == project.id,
            )
        )
    ).first() is not None
    why = service.not_requestable(
        entry, project.slug, granted=granted, standing=await service.standing_of(session, entry)
    )
    if why is not None:
        raise conflict(why)
    refused, warning = await service.data_verdict(session, organisation, project, entry)
    if refused is not None:
        raise conflict(refused)
    who = _who(principal)
    if await service.count_pending(session, organisation.id, who) >= service.MAX_PENDING_REQUESTS:
        raise ApiError(
            429,
            "Too many requests",
            f"you already have {service.MAX_PENDING_REQUESTS} requests waiting: wait for a decision",
        )
    row = ModelRequestRow(
        org_id=organisation.id,
        entry_id=entry.id,
        project_id=project.id,
        requested_by=who,
        reason=body.reason,
        status="pending",
        data_warning=warning,
    )
    try:
        async with session.begin_nested():
            session.add(row)
    except IntegrityError:  # asked by another call between the read and the write
        waiting = await service.pending_of(session, entry.id, project.id)
        if waiting is None:
            raise
        response.status_code = status.HTTP_200_OK
        return _dto(waiting, entry, project.slug)
    await _audit(session, principal, "model.request.created", row, entry, project.slug, reason=row.reason)
    await service.tell_the_administrators(session, organisation, project, row)
    return _dto(row, entry, project.slug)


async def _entry(session: AsyncSession, organisation: Organization, entry_id: str) -> ModelCatalogueRow:
    row = await session.get(ModelCatalogueRow, entry_id)
    if row is None or row.org_id != organisation.id:
        raise not_found("Model catalogue entry", entry_id)
    return row


async def _pending(
    session: AsyncSession, organisation: Organization, request_id: str
) -> tuple[ModelRequestRow, ModelCatalogueRow, Project]:
    """The request with its entry and project, locked for the decision; 404 for another organisation's."""
    row = await session.get(ModelRequestRow, request_id, with_for_update=True)
    if row is None or row.org_id != organisation.id:
        raise not_found("Model request", request_id)
    entry = await session.get_one(ModelCatalogueRow, row.entry_id)
    project = await session.get_one(Project, row.project_id)
    return row, entry, project


def _still_pending(row: ModelRequestRow) -> None:
    if row.status != "pending":
        raise conflict(f"the request is already {row.status}")


def _decided(row: ModelRequestRow, principal: Me, status_: ModelRequestStatus) -> None:
    row.status = status_
    row.decided_by = _who(principal)
    row.decided_at = utcnow()


async def _audit(
    session: AsyncSession,
    principal: Me,
    action: str,
    row: ModelRequestRow,
    entry: ModelCatalogueRow,
    project: str,
    **said: str,
) -> None:
    await record(
        session,
        principal,
        action,
        org_id=row.org_id,
        target_type="model_request",
        target_id=row.id,
        model=entry.model_name,
        project=project,
        **said,
    )


@router.post(
    "/orgs/{org}/models/requests/{request_id}/approve",
    response_model=ModelRequest,
    operation_id="approveModelRequest",
)
async def approve_model_request(
    org: str, request_id: RequestId, body: ModelRequestApprove, session: Db, principal: Me
) -> ModelRequest:
    """For the project: a grant. For the organisation: the entry is enabled."""
    require_person_session(principal, "approving a model request")
    _manage(principal, org)
    organisation = await organisation_by_slug(session, org)
    row, entry, project = await _pending(session, organisation, request_id)
    _still_pending(row)
    _decided(row, principal, "approved")
    row.decision_scope = body.scope
    if body.scope == "project":
        await model_grants.grant(session, entry, project, principal, request_id=row.id)
    elif not entry.enabled:
        entry.enabled = True
        entry.updated_by = principal.email
        entry.updated_at = utcnow()
        await record(
            session, principal, "models.catalogue.update", org_id=organisation.id, target_type="model",
            target_id=entry.id, model=entry.model_name, changes=["enabled"],
        )  # fmt: skip
    await session.flush()
    await _audit(session, principal, "model.request.approved", row, entry, project.slug, scope=body.scope)
    await service.tell_the_asker(session, organisation, project, row, entry.model_name)
    return _dto(row, entry, project.slug)


@router.post(
    "/orgs/{org}/models/requests/{request_id}/refuse",
    response_model=ModelRequest,
    operation_id="refuseModelRequest",
)
async def refuse_model_request(
    org: str, request_id: RequestId, body: ModelRequestRefuse, session: Db, principal: Me
) -> ModelRequest:
    """With a reason, which the asker reads."""
    require_person_session(principal, "refusing a model request")
    _manage(principal, org)
    organisation = await organisation_by_slug(session, org)
    row, entry, project = await _pending(session, organisation, request_id)
    _still_pending(row)
    _decided(row, principal, "refused")
    row.decision_reason = body.reason
    await session.flush()
    await _audit(session, principal, "model.request.refused", row, entry, project.slug, reason=body.reason)
    await service.tell_the_asker(session, organisation, project, row, entry.model_name)
    return _dto(row, entry, project.slug)


@router.post(
    "/orgs/{org}/models/requests/{request_id}/withdraw",
    response_model=ModelRequest,
    operation_id="withdrawModelRequest",
)
async def withdraw_model_request(org: str, request_id: RequestId, session: Db, principal: Me) -> ModelRequest:
    """The asker alone takes a pending request back."""
    _read(principal, org)
    organisation = await organisation_by_slug(session, org)
    row, entry, project = await _pending(session, organisation, request_id)
    if row.requested_by.lower() != _who(principal).lower():
        raise forbidden("only the person who asked withdraws their request")
    _still_pending(row)
    _decided(row, principal, "withdrawn")
    await session.flush()
    await _audit(session, principal, "model.request.withdrawn", row, entry, project.slug)
    return _dto(row, entry, project.slug)
