# SPDX-License-Identifier: Apache-2.0
"""Customers moved from one version to the next: the operations of `/orgs/{org}/app-rollouts` (S112-43,
`services/apps/rollouts.py`)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, ConfigDict, Field

from ...db.models import Organization
from ...db.session import run_after_commit
from ...deps import Db, Me, Page
from ...errors import forbidden
from ...rbac import Permission, Principal
from ...schemas import PageMeta
from ...services.apps import rollouts
from ...services.organisations import organisation_by_slug
from .installations import AppMissing

router = APIRouter(tags=["apps"])

RolloutStatus = Literal["planned", "running", "waiting", "stopped", "done"]
StepStatus = Literal["planned", "running", "done", "unchanged", "failed", "skipped"]


class AppRolloutStart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app: str = Field(max_length=129)
    version: str = Field(max_length=128)
    installations: list[str] | None = Field(default=None, max_length=500)
    first: list[str] | None = Field(default=None, max_length=50)
    dry_run: bool = False


class AppRolloutControl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["continue", "stop"]


class AppRolloutStepDto(BaseModel):
    installation: str
    project: str
    customer: str
    from_version: str
    status: StepStatus
    changes: list[str] = Field(default_factory=list)
    blocked_by: list[str] = Field(default_factory=list)
    missing: list[AppMissing] = Field(default_factory=list)
    code: Literal["workflow_edited", "setting_invalid", "version_changed", "error"] | None = None
    detail: str | None = None


class AppRolloutCounts(BaseModel):
    planned: int
    running: int
    done: int
    unchanged: int
    failed: int
    skipped: int


class AppRolloutDto(BaseModel):
    id: str | None
    dry_run: bool = False
    app: str
    to_version: str
    status: RolloutStatus
    started_by: str | None
    started_at: datetime | None
    ended_at: datetime | None = None
    counts: AppRolloutCounts
    steps: list[AppRolloutStepDto]


class AppRolloutPage(BaseModel):
    items: list[AppRolloutDto]
    meta: PageMeta


async def _managed(session: Db, principal: Principal, org: str) -> Organization:
    if not principal.can(Permission.APP_MANAGE, org):
        raise forbidden(f"managing the apps of {org[:64]} takes being its org_admin")
    return await organisation_by_slug(session, org)


@router.get("/orgs/{org}/app-rollouts", response_model=AppRolloutPage, operation_id="listAppRollouts")
async def list_app_rollouts(
    org: str,
    session: Db,
    principal: Me,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> AppRolloutPage:
    organisation = await _managed(session, principal, org)
    items, meta = await rollouts.listed(session, org, Page(cursor=cursor, limit=limit))
    # A pass whose start was lost is started by whoever looks at it.
    for item in items:
        if item["status"] in ("planned", "running"):
            await rollouts.wake(organisation.id, organisation.slug, item["id"], signal=False)
    return AppRolloutPage(items=[AppRolloutDto(**item) for item in items], meta=meta)


@router.post(
    "/orgs/{org}/app-rollouts",
    response_model=AppRolloutDto,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="startAppRollout",
)
async def start_app_rollout(org: str, body: AppRolloutStart, session: Db, principal: Me) -> AppRolloutDto:
    organisation = await _managed(session, principal, org)
    org_id, slug = organisation.id, organisation.slug
    started = await rollouts.start(
        session,
        principal,
        org,
        app=body.app,
        version=body.version,
        only=body.installations,
        first=body.first,
        dry_run=body.dry_run,
    )
    answer = AppRolloutDto(**started)
    if answer.id is not None:
        await session.commit()
        await run_after_commit(session)
        if answer.status == "planned":
            await rollouts.wake(org_id, slug, answer.id, signal=False)
    return answer


@router.get("/orgs/{org}/app-rollouts/{id}", response_model=AppRolloutDto, operation_id="getAppRollout")
async def get_app_rollout(org: str, id: str, session: Db, principal: Me) -> AppRolloutDto:
    organisation = await _managed(session, principal, org)
    found = AppRolloutDto(**await rollouts.one(session, org, id))
    if found.status in ("planned", "running"):
        await rollouts.wake(organisation.id, organisation.slug, id, signal=False)
    return found


@router.post(
    "/orgs/{org}/app-rollouts/{id}/control",
    response_model=AppRolloutDto,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="controlAppRollout",
)
async def control_app_rollout(
    org: str,
    id: str,
    body: AppRolloutControl,
    session: Db,
    principal: Me,
) -> AppRolloutDto:
    organisation = await _managed(session, principal, org)
    org_id, slug = organisation.id, organisation.slug
    answer = AppRolloutDto(**await rollouts.control(session, principal, org, id, body.action))
    await session.commit()
    await run_after_commit(session)
    await rollouts.wake(org_id, slug, id)
    return answer
