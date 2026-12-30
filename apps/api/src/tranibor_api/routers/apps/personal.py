# SPDX-License-Identifier: Apache-2.0
"""An app a member installs for themselves (ADR 0401): `installPersonalApp` and `getPersonalApp`. A member's
own routes: the person is the caller, never a name in the request."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from ...db.models import AppInstallation, Project
from ...db.session import run_after_commit
from ...deps import Config, Db, Me
from ...services import confidential
from ...services.apps import installations
from ...services.apps.addresses import app_url
from .installations import AppMissing, AppProject, Status

router = APIRouter(tags=["apps"])


class AppPersonalInstall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plugin: str = Field(max_length=64)
    app: str = Field(max_length=64)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    language: Literal["en", "fr"] | None = None
    time_zone: str | None = Field(default=None, max_length=64)
    settings: dict[str, Any] = Field(default_factory=dict)


class AppPersonal(BaseModel):
    slug: str
    plugin: str
    app: str
    version: str
    status: Status
    project: AppProject
    address: str
    language: str
    time_zone: str
    settings: dict[str, Any]
    missing: list[AppMissing]


async def _dto(session: Db, org: str, row: AppInstallation, settings: Config) -> AppPersonal:
    async with confidential.unfiltered(session):
        project = (await session.execute(select(Project).where(Project.id == row.project_id))).scalar_one()
    return AppPersonal(
        slug=row.slug,
        plugin=row.plugin,
        app=row.app_name,
        version=row.plugin_version,
        status="suspended" if row.suspended_at is not None else row.status,
        project=AppProject(id=project.id, slug=project.slug, name=project.name),
        address=(await app_url(org, row.slug, settings=settings)).rstrip("/"),
        language=row.language,
        time_zone=row.time_zone,
        settings=row.settings,
        missing=[AppMissing(**item) for item in row.missing],
    )


@router.post(
    "/orgs/{org}/personal-apps",
    response_model=AppPersonal,
    status_code=status.HTTP_201_CREATED,
    operation_id="installPersonalApp",
)
async def install_personal_app(
    org: str,
    body: AppPersonalInstall,
    session: Db,
    principal: Me,
    settings: Config,
    idempotency_key: Annotated[str, Header(min_length=8, max_length=100)],
) -> AppPersonal:
    done = await installations.install_for_oneself(
        session,
        principal,
        org,
        installations.PersonalRequest(
            plugin=body.plugin,
            app=body.app,
            slug=body.slug,
            language=body.language,
            time_zone=body.time_zone,
            settings=body.settings,
        ),
        key=idempotency_key,
        digest=installations.request_digest(body.model_dump(mode="json", exclude_unset=True)),
    )
    answer = await _dto(session, org, done.installation, settings)
    project_id = done.installation.project_id
    await session.commit()
    await run_after_commit(session)
    await installations.provision(principal, org, project_id)
    return answer


@router.get("/orgs/{org}/personal-apps/{app}", response_model=AppPersonal, operation_id="getPersonalApp")
async def get_personal_app(org: str, app: str, session: Db, principal: Me, settings: Config) -> AppPersonal:
    """What is missing is computed again here: the account connected since, for one."""
    row = await installations.own(session, principal, org, app)
    await installations.refresh(session, row)
    return await _dto(session, org, row, settings)
