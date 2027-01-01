# SPDX-License-Identifier: Apache-2.0
"""The apps a member installs for themselves (ADR 0401): a member's own routes. The person is the caller,
never a name in the request; an administrator has no route here to another's app. Every route asks for the
person's own session (`installations.require_member`): a token reaches none."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from tranibor_core.plugins import app_personal

from ... import audit
from ...db.models import AppInstallation, Project
from ...db.session import release_connection, run_after_commit
from ...deps import Config, Db, Me
from ...services import confidential
from ...services.apps import exports, installations, personal_own
from ...services.apps.addresses import app_url
from ...services.plugin_files import app_at
from .exports import AppExportDto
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


class AppPersonalNeed(BaseModel):
    connector: str
    as_: str = Field(alias="as")
    why: str | None = None
    reads: list[str]
    operations: list[str]
    unshown: dict[str, list[str]]


class AppPersonalUpdate(BaseModel):
    version: str
    digest: str
    adds: list[str]
    needs: list[AppPersonalNeed]


class AppPersonalOffer(BaseModel):
    plugin: str
    app: str
    display: str
    description: str | None = None
    version: str
    settings: dict[str, Any]
    needs: list[AppPersonalNeed]


class AppPersonalChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: dict[str, Any] | None = None
    time_zone: str | None = Field(default=None, max_length=64)
    language: Literal["en", "fr"] | None = None


class AppPersonalVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    digest: str = Field(max_length=80)


class AppPhoneLink(BaseModel):
    link: str
    expires_at: datetime


class AppPersonal(BaseModel):
    slug: str
    plugin: str
    app: str
    display: str
    version: str
    status: Status
    project: AppProject
    address: str
    language: str
    time_zone: str
    settings: dict[str, Any]
    missing: list[AppMissing]
    settings_schema: dict[str, Any]
    agreed: list[AppPersonalNeed]
    update: AppPersonalUpdate | None = None
    latest_export: AppExportDto | None = None


class AppPersonalList(BaseModel):
    enabled: bool
    offers: list[AppPersonalOffer]
    items: list[AppPersonal]


def _needs(agreed: dict[str, Any], document: dict[str, Any] | None) -> list[AppPersonalNeed]:
    return [AppPersonalNeed.model_validate(one) for one in app_personal.described(agreed, document)]


def _display(document: dict[str, Any], app: str) -> str:
    return (document.get("metadata") or {}).get("display") or app


async def _dto(session: Db, org: str, row: AppInstallation, settings: Config) -> AppPersonal:
    async with confidential.unfiltered(session):
        project = (await session.execute(select(Project).where(Project.id == row.project_id))).scalar_one()
        files = await app_at(session, row.org_id, row.plugin_digest, row.app_name)
        there = await personal_own.newer(session, row, project)
    document = dict(files.document) if files is not None else {}
    asked = await exports.latest(session, row.id)
    return AppPersonal(
        slug=row.slug,
        plugin=row.plugin,
        app=row.app_name,
        display=_display(document, row.app_name),
        version=row.plugin_version,
        status="suspended" if row.suspended_at is not None else row.status,
        project=AppProject(id=project.id, slug=project.slug, name=project.name),
        address=(await app_url(org, row.slug, settings=settings)).rstrip("/"),
        language=row.language,
        time_zone=row.time_zone,
        settings=row.settings,
        missing=[AppMissing(**item) for item in row.missing],
        settings_schema=document.get("settings") or {},
        agreed=_needs(project.app_agreed or {}, document),
        update=AppPersonalUpdate(
            version=there.version,
            digest=there.digest,
            adds=there.adds,
            needs=_needs(app_personal.agreement(there.document), there.document),
        )
        if there is not None
        else None,
        latest_export=AppExportDto(**exports.described(asked)) if asked else None,
    )


@router.get("/orgs/{org}/personal-apps", response_model=AppPersonalList, operation_id="listPersonalApps")
async def list_personal_apps(org: str, session: Db, principal: Me, settings: Config) -> AppPersonalList:
    organisation, offered, mine = await personal_own.listed(session, principal, org)
    return AppPersonalList(
        enabled=app_personal.personal_apps_of(organisation.settings) != app_personal.OFF,
        offers=[
            AppPersonalOffer(
                plugin=one.plugin,
                app=one.app,
                display=_display(one.document, one.app),
                description=(one.document.get("metadata") or {}).get("description"),
                version=one.version,
                settings=one.document.get("settings") or {},
                needs=_needs(app_personal.agreement(one.document), one.document),
            )
            for one in offered
        ],
        items=[await _dto(session, org, row, settings) for row in mine],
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


@router.patch("/orgs/{org}/personal-apps/{app}", response_model=AppPersonal, operation_id="updatePersonalApp")
async def update_personal_app(
    org: str, app: str, body: AppPersonalChange, session: Db, principal: Me, settings: Config
) -> AppPersonal:
    row = await installations.own(session, principal, org, app)
    if changes := body.model_dump(exclude_none=True):
        await installations.change(session, principal, row, changes)
    return await _dto(session, org, row, settings)


@router.delete(
    "/orgs/{org}/personal-apps/{app}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="removePersonalApp",
)
async def remove_personal_app(org: str, app: str, session: Db, principal: Me) -> Response:
    row = await installations.own(session, principal, org, app)
    await installations.remove(session, principal, row.org_id, row.slug)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/orgs/{org}/personal-apps/{app}/version",
    response_model=AppPersonal,
    operation_id="updatePersonalAppVersion",
)
async def update_personal_app_version(
    org: str, app: str, body: AppPersonalVersion, session: Db, principal: Me, settings: Config
) -> AppPersonal:
    row = await personal_own.move(session, principal, org, app, body.digest)
    answer = await _dto(session, org, row, settings)
    project_id = row.project_id
    await session.commit()
    await run_after_commit(session)
    await installations.provision(principal, org, project_id)
    return answer


@router.post(
    "/orgs/{org}/personal-apps/{app}/phone-link",
    response_model=AppPhoneLink,
    status_code=status.HTTP_201_CREATED,
    operation_id="linkPersonalAppPhone",
)
async def link_personal_app_phone(
    org: str, app: str, session: Db, principal: Me, settings: Config, response: Response
) -> AppPhoneLink:
    link, expires_at = await personal_own.phone_link(session, principal, org, app, settings)
    response.headers["Cache-Control"] = "no-store"
    return AppPhoneLink(link=link, expires_at=expires_at)


@router.post(
    "/orgs/{org}/personal-apps/{app}/exports",
    response_model=AppExportDto,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="exportPersonalApp",
)
async def export_personal_app(org: str, app: str, session: Db, principal: Me) -> AppExportDto:
    installation = await installations.own(session, principal, org, app)
    row = await exports.ask(session, principal, installation)
    await audit.record(
        session,
        principal,
        "app.export",
        org_id=installation.org_id,
        target_type="app_installation",
        target_id=installation.id,
        export=row.id,
    )
    return AppExportDto(**exports.described(row))


@router.get(
    "/orgs/{org}/personal-apps/{app}/exports/{id}",
    response_model=AppExportDto,
    operation_id="getPersonalAppExport",
)
async def get_personal_app_export(org: str, app: str, id: str, session: Db, principal: Me) -> AppExportDto:
    installation = await installations.own(session, principal, org, app)
    return AppExportDto(**exports.described(await exports.one(session, installation, id)))


@router.get(
    "/orgs/{org}/personal-apps/{app}/exports/{id}/file",
    operation_id="downloadPersonalAppExport",
    response_class=StreamingResponse,
    responses={200: {"content": {exports.MEDIA_TYPE: {}}}},
)
async def download_personal_app_export(
    org: str, app: str, id: str, session: Db, principal: Me
) -> StreamingResponse:
    installation = await installations.own(session, principal, org, app)
    row = await exports.one(session, installation, id)
    body = await exports.content(row)
    await audit.record(
        session,
        principal,
        "app.export.download",
        org_id=installation.org_id,
        target_type="app_installation",
        target_id=installation.id,
        export=row.id,
    )
    headers = {
        "Content-Disposition": f'attachment; filename="{installation.slug}-export.zip"',
        "Cache-Control": "private, no-store",
    }
    if row.bytes is not None:
        headers["Content-Length"] = str(row.bytes)
    await release_connection(session)
    return StreamingResponse(body, media_type=exports.MEDIA_TYPE, headers=headers)
