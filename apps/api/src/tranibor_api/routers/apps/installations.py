# SPDX-License-Identifier: Apache-2.0
"""An organisation's customers, for its administrator: `listInstallableApps` and the operations of
`/orgs/{org}/apps` and `/orgs/{org}/apps/{app}` (S112-24, `services/apps/installations.py`)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from tranibor_core import utcnow

from ...db.models import AppInstallation, Organization
from ...db.session import run_after_commit
from ...deps import Config, Db, Me, Page
from ...errors import forbidden
from ...keyset import keyset_page
from ...rbac import Permission, Principal
from ...schemas import PageMeta
from ...services import confidential
from ...services.apps import exports, installations, usage
from ...services.organisations import organisation_by_slug
from .exports import AppExportDto
from .people import AppInvitationCreate, AppInvitationCreated, AppInvitationDto
from .usage import AppUsageDto, answered

router = APIRouter(tags=["apps"])

Language = Literal["en", "fr"]
ProjectRole = Literal["project_owner", "contributor", "approver", "viewer"]
Status = Literal["incomplete", "ready", "suspended"]


class AppLook(BaseModel):
    model_config = ConfigDict(extra="forbid")

    colour: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    logo: str | None = Field(default=None, max_length=90_000)


class AppTeamMember(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: str
    role: ProjectRole


class AppInstall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plugin: str = Field(max_length=64)
    app: str = Field(max_length=64)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    customer: str = Field(min_length=1, max_length=120)
    reference: str | None = Field(default=None, max_length=120)
    language: Language | None = None
    time_zone: str | None = Field(default=None, max_length=64)
    settings: dict[str, Any] = Field(default_factory=dict)
    look: AppLook | None = None
    project: str | None = Field(default=None, max_length=63)
    team: list[AppTeamMember] | None = Field(default=None, max_length=50)
    people: list[AppInvitationCreate] = Field(default_factory=list, max_length=20)


class AppInstallationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer: str | None = Field(default=None, min_length=1, max_length=120)
    reference: str | None = Field(default=None, max_length=120)
    language: Language | None = None
    time_zone: str | None = Field(default=None, max_length=64)
    settings: dict[str, Any] | None = None
    look: AppLook | None = None
    status: Literal["ready", "suspended"] | None = None


class AppMissing(BaseModel):
    code: str
    says: str
    name: str | None = None
    operation: str | None = None
    server: str | None = None
    profile: str | None = None
    #: For `account_not_connected` (a personal app, ADR 0401).
    connect_url: str | None = Field(default=None, exclude_if=lambda v: v is None)


class AppProject(BaseModel):
    id: str
    slug: str
    name: str


class AppInstallationDto(BaseModel):
    slug: str
    plugin: str
    app: str
    version: str
    available_version: str | None = None
    customer: str
    reference: str | None = None
    status: Status
    may_open: bool
    #: True: one person's own app (ADR 0401); absent for a customer.
    personal: bool = Field(default=False, exclude_if=lambda v: not v)
    project: AppProject
    owners: list[str] = Field(default_factory=list)
    address: str
    look: dict[str, str] = Field(default_factory=dict)
    language: str
    time_zone: str
    currency: str
    settings: dict[str, Any]
    missing: list[AppMissing]
    people: int
    held: int
    waiting_since: datetime | None = None
    last_seen_at: datetime | None = None
    created_at: datetime
    usage: AppUsageDto | None = Field(default=None, exclude_if=lambda v: v is None)
    #: In `getAppInstallation` only.
    usage_history: list[AppUsageDto] | None = Field(default=None, exclude_if=lambda v: v is None)
    #: In `getAppInstallation` only.
    latest_export: AppExportDto | None = Field(default=None, exclude_if=lambda v: v is None)
    #: In the first answer of `installApp` only.
    invitations: list[AppInvitationCreated] | None = Field(default=None, exclude_if=lambda v: v is None)


class AppVersionCount(BaseModel):
    app: str
    version: str
    installations: int


class AppInstallationPage(BaseModel):
    items: list[AppInstallationDto]
    meta: PageMeta
    versions: list[AppVersionCount]


class InstallableAppList(BaseModel):
    items: list[dict[str, Any]]


async def _managed(session: Db, principal: Principal, org: str) -> Organization:
    if not principal.can(Permission.APP_MANAGE, org):
        raise forbidden(f"managing the apps of {org[:64]} takes being its org_admin")
    return await organisation_by_slug(session, org)


async def _one(
    session: Db, principal: Principal, organisation: Organization, row: AppInstallation, settings: Config
) -> AppInstallationDto:
    (described,) = await installations.describe(session, principal, organisation, [row], settings)
    return _dto(described)


def _dto(described: dict[str, Any]) -> AppInstallationDto:
    found = described.pop("usage")
    return AppInstallationDto(**described, usage=answered(found) if found is not None else None)


@router.get(
    "/orgs/{org}/app-catalogue", response_model=InstallableAppList, operation_id="listInstallableApps"
)
async def list_installable_apps(org: str, session: Db, principal: Me) -> InstallableAppList:
    organisation = await _managed(session, principal, org)
    return InstallableAppList(items=await installations.installable(session, organisation.id))


@router.get("/orgs/{org}/apps", response_model=AppInstallationPage, operation_id="listAppInstallations")
async def list_app_installations(  # noqa: PLR0913 - the contract's filters
    org: str,
    session: Db,
    principal: Me,
    settings: Config,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    q: Annotated[str | None, Query(max_length=200)] = None,
    app: Annotated[str | None, Query(max_length=128)] = None,
    version: Annotated[str | None, Query(max_length=128)] = None,
    status_: Annotated[Status | None, Query(alias="status")] = None,
) -> AppInstallationPage:
    organisation = await _managed(session, principal, org)
    query = select(AppInstallation).where(AppInstallation.org_id == organisation.id)
    if q:
        query = query.where(AppInstallation.customer.icontains(q, autoescape=True))
    if app:
        plugin, _, name = app.partition("/")
        query = query.where(AppInstallation.plugin == plugin, AppInstallation.app_name == name)
    if version:
        query = query.where(AppInstallation.plugin_version == version)
    if status_ == "suspended":
        query = query.where(AppInstallation.suspended_at.is_not(None))
    elif status_:
        query = query.where(AppInstallation.suspended_at.is_(None), AppInstallation.status == status_)
    async with confidential.unfiltered(session):
        rows, meta = await keyset_page(
            session,
            query,
            sort=AppInstallation.customer,
            tiebreak=AppInstallation.id,
            page=Page(cursor=cursor, limit=limit),
            descending=False,
        )
    described = await installations.describe(session, principal, organisation, rows, settings)
    return AppInstallationPage(
        items=[_dto(item) for item in described],
        meta=meta,
        versions=[AppVersionCount(**c) for c in await installations.version_counts(session, organisation.id)],
    )


def _invited(entry: installations.Invited, invited_by: str) -> AppInvitationCreated:
    row = entry.invitation
    return AppInvitationCreated(
        invitation=AppInvitationDto(
            id=row.id, email=row.email, role=row.role, expires_at=row.expires_at, invited_by=invited_by
        ),
        link=entry.link,
        mailed=False,
    )


@router.post(
    "/orgs/{org}/apps",
    response_model=AppInstallationDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="installApp",
)
async def install_app(
    org: str,
    body: AppInstall,
    session: Db,
    principal: Me,
    settings: Config,
    idempotency_key: Annotated[str, Header(min_length=8, max_length=100)],
) -> AppInstallationDto:
    """All or nothing: one transaction. The mails and the project's provisioning follow the commit."""
    organisation = await _managed(session, principal, org)
    request = installations.Request(
        plugin=body.plugin,
        app=body.app,
        slug=body.slug,
        customer=body.customer,
        reference=body.reference,
        language=body.language,
        time_zone=body.time_zone,
        settings=body.settings,
        look=body.look.model_dump(exclude_none=True) if body.look else None,
        project=body.project,
        team=[(m.user, m.role) for m in body.team] if body.team is not None else None,
        people=[(p.email, p.display_name, p.role, p.send_mail) for p in body.people],
    )
    done = await installations.install(
        session,
        principal,
        org,
        request,
        key=idempotency_key,
        digest=installations.request_digest(body.model_dump(mode="json", exclude_unset=True)),
        settings=settings,
    )
    answer = await _one(session, principal, organisation, done.installation, settings)
    if done.new:
        answer.invitations = [_invited(entry, principal.email) for entry in done.invitations]
    project_id = done.installation.project_id
    await session.commit()
    await run_after_commit(session)
    if answer.invitations and done.send is not None:
        for entry, out in zip(done.invitations, answer.invitations, strict=True):
            if entry.message is not None:
                out.mailed = await done.send(out.invitation.email, entry.message)
    await installations.provision(principal, org, project_id)
    return answer


@router.get("/orgs/{org}/apps/{app}", response_model=AppInstallationDto, operation_id="getAppInstallation")
async def get_app_installation(
    org: str, app: str, session: Db, principal: Me, settings: Config
) -> AppInstallationDto:
    """What is missing is computed again here, and kept for the list."""
    organisation = await _managed(session, principal, org)
    row = await installations.one(session, organisation.id, app, held=True)
    await installations.refresh(session, row)
    answer = await _one(session, principal, organisation, row, settings)
    months = usage.history_months(utcnow())
    past = (await usage.of_installations(session, organisation, [row], months))[row.id]
    answer.usage_history = [one for one in map(answered, past) if one is not None]
    if asked := await exports.latest(session, row.id):
        answer.latest_export = AppExportDto(**exports.described(asked))
    return answer


@router.patch(
    "/orgs/{org}/apps/{app}", response_model=AppInstallationDto, operation_id="updateAppInstallation"
)
async def update_app_installation(
    org: str, app: str, body: AppInstallationUpdate, session: Db, principal: Me, settings: Config
) -> AppInstallationDto:
    organisation = await _managed(session, principal, org)
    changes = body.model_dump(mode="json", exclude_unset=True)
    if changes.get("look") is not None:
        changes["look"] = body.look.model_dump(exclude_none=True) if body.look else {}
    row = await installations.one(session, organisation.id, app, held=True)
    if changes:
        await installations.change(session, principal, row, changes)
    return await _one(session, principal, organisation, row, settings)


@router.delete(
    "/orgs/{org}/apps/{app}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="removeAppInstallation",
)
async def remove_app_installation(org: str, app: str, session: Db, principal: Me) -> Response:
    organisation = await _managed(session, principal, org)
    await installations.remove(session, principal, organisation.id, app)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
