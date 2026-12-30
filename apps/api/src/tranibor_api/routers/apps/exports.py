# SPDX-License-Identifier: Apache-2.0
"""A customer's data taken out: `exportAppCustomer`, `getAppExport`, `downloadAppExport` (S112-45).

For the organisation's administrator, who asks for it and hands it to the customer. Fetching one is the
person's own gesture, in their session: an API token takes nobody's data away."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ... import audit
from ...db.models import AppInstallation, Organization
from ...db.session import release_connection
from ...decision_session import require_person_session
from ...deps import Db, Me
from ...errors import forbidden
from ...rbac import Permission, Principal
from ...services.apps import exports, installations
from ...services.organisations import organisation_by_slug

router = APIRouter(tags=["apps"])


class AppExportDto(BaseModel):
    id: str
    status: Literal["preparing", "ready", "failed", "expired"]
    asked_at: datetime
    expires_at: datetime | None = None
    bytes: int | None = None


async def _managed(
    session: Db, principal: Principal, org: str, app: str
) -> tuple[Organization, AppInstallation]:
    if not principal.can(Permission.APP_MANAGE, org):
        raise forbidden(f"managing the apps of {org[:64]} takes being its org_admin")
    organisation = await organisation_by_slug(session, org)
    installation = await installations.one(session, organisation.id, app)
    await installations.refuse_unless_the_person(session, principal, installation, "a copy of its data")
    return organisation, installation


@router.post(
    "/orgs/{org}/apps/{app}/exports",
    response_model=AppExportDto,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="exportAppCustomer",
)
async def export_app_customer(org: str, app: str, session: Db, principal: Me) -> AppExportDto:
    organisation, installation = await _managed(session, principal, org, app)
    row = await exports.ask(session, principal, installation)
    await audit.record(
        session,
        principal,
        "app.export",
        org_id=organisation.id,
        target_type="app_installation",
        target_id=installation.id,
        export=row.id,
    )
    return AppExportDto(**exports.described(row))


@router.get("/orgs/{org}/apps/{app}/exports/{id}", response_model=AppExportDto, operation_id="getAppExport")
async def get_app_export(org: str, app: str, id: str, session: Db, principal: Me) -> AppExportDto:
    _, installation = await _managed(session, principal, org, app)
    require_person_session(principal, "following an export of a customer's data")
    return AppExportDto(**exports.described(await exports.one(session, installation, id)))


@router.get(
    "/orgs/{org}/apps/{app}/exports/{id}/file",
    operation_id="downloadAppExport",
    response_class=StreamingResponse,
    responses={200: {"content": {exports.MEDIA_TYPE: {}}}},
)
async def download_app_export(org: str, app: str, id: str, session: Db, principal: Me) -> StreamingResponse:
    organisation, installation = await _managed(session, principal, org, app)
    require_person_session(principal, "downloading a customer's data")
    row = await exports.one(session, installation, id)
    body = await exports.content(row)
    await audit.record(
        session,
        principal,
        "app.export.download",
        org_id=organisation.id,
        target_type="app_installation",
        target_id=installation.id,
        export=row.id,
    )
    headers = {
        # The slug is a word of `[a-z0-9-]`: it needs no quoting.
        "Content-Disposition": f'attachment; filename="{installation.slug}-export.zip"',
        "Cache-Control": "private, no-store",
    }
    if row.bytes is not None:
        headers["Content-Length"] = str(row.bytes)
    # The journal's row is written and no connection is held while the bytes go.
    await release_connection(session)
    return StreamingResponse(body, media_type=exports.MEDIA_TYPE, headers=headers)
