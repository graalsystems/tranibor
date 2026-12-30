# SPDX-License-Identifier: Apache-2.0
"""Who opens one customer's app: `listAppPeople`, `inviteToApp`, `revokeAppInvitation`, `removeAppPerson`
(S112-23). The organisation's administrator's (`app:manage`)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from ... import audit
from ...app_sessions import APP_SUSPENDED
from ...db.models import AppInstallation, AppInvitation, Organization
from ...db.session import in_platform_scope
from ...deps import Config, Db, Me
from ...errors import conflict, forbidden, not_found, unprocessable
from ...rbac import Permission, Principal
from ...services import confidential
from ...services.apps import mail, manifest, people
from ...services.organisations import organisation_by_slug
from ...services.plugin_files import app_at
from ...tenant_host import org_base_url

router = APIRouter(tags=["apps"])


class AppInvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=254)
    display_name: str | None = Field(default=None, max_length=120)
    role: str
    send_mail: bool = False


class AppInvitationDto(BaseModel):
    id: str
    email: str
    role: str
    expires_at: datetime
    invited_by: str | None = None


class AppInvitationCreated(BaseModel):
    invitation: AppInvitationDto
    link: str
    mailed: bool


class AppPerson(BaseModel):
    id: str
    email: str
    display_name: str | None = None
    role: str
    since: datetime
    last_seen_at: datetime | None = None
    phone: bool = False


class AppPeople(BaseModel):
    people: list[AppPerson]
    invitations: list[AppInvitationDto]


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _invitation(row: AppInvitation, invited_by: str | None) -> AppInvitationDto:
    return AppInvitationDto(
        id=row.id,
        email=row.email,
        role=row.role,
        expires_at=_aware(row.expires_at),
        invited_by=invited_by,
    )


@asynccontextmanager
async def _customer(
    session: Db, principal: Principal, org: str, app: str, *, held: bool = False
) -> AsyncIterator[tuple[Organization, AppInstallation]]:
    """The installation, for who manages the organisation's apps, then the platform's scope on it: the
    database hides its people's rows from an administrator. `held` keeps its row until the commit."""
    if not principal.can(Permission.APP_MANAGE, org):
        raise forbidden(f"managing the apps of {org[:64]} takes being its org_admin")
    organisation = await organisation_by_slug(session, org)
    query = select(AppInstallation).where(
        AppInstallation.org_id == organisation.id, AppInstallation.slug == app
    )
    if held:
        # Not the strongest lock: whoever joins writes a row that refers to this one.
        query = query.with_for_update(key_share=True)
    async with confidential.unfiltered(session), in_platform_scope(session):
        installation = (await session.execute(query)).scalar_one_or_none()
        if installation is None:
            raise not_found("App", f"{org}/{app}")
        yield organisation, installation


async def _record(
    session: Db, principal: Principal, action: str, installation: AppInstallation, **payload: Any
) -> None:
    await audit.record(
        session,
        principal,
        action,
        org_id=installation.org_id,
        target_type="app_installation",
        target_id=installation.id,
        **payload,
    )


@router.get("/orgs/{org}/apps/{app}/people", response_model=AppPeople, operation_id="listAppPeople")
async def list_app_people(org: str, app: str, session: Db, principal: Me) -> AppPeople:
    async with _customer(session, principal, org, app) as (_, installation):
        held, waiting = await people.listed(session, installation.id)
    return AppPeople(
        people=[
            AppPerson(
                id=person.grant.id,
                email=person.user.email,
                display_name=person.display_name,
                role=person.grant.role,
                since=_aware(person.grant.created_at),
                last_seen_at=_aware(person.last_seen_at) if person.last_seen_at else None,
                phone=person.phone,
            )
            for person in held
        ],
        invitations=[_invitation(row, sender) for row, sender in waiting],
    )


@router.post(
    "/orgs/{org}/apps/{app}/invitations",
    response_model=AppInvitationCreated,
    status_code=status.HTTP_201_CREATED,
    operation_id="inviteToApp",
)
async def invite_to_app(
    org: str, app: str, body: AppInvitationCreate, session: Db, principal: Me, settings: Config
) -> AppInvitationCreated:
    """The link is given once. It is mailed too when asked and the organisation can send mail; a mail that
    does not leave is said by `mailed`, never by an error: the link is there to send another way."""
    async with _customer(session, principal, org, app, held=True) as (organisation, installation):
        if installation.suspended_at is not None:
            raise conflict("this app is suspended: nobody can join it", extra={"code": APP_SUSPENDED})
        address = people.address_of(body.email)
        if address is None:
            raise unprocessable("not an e-mail address", extra={"code": "email_invalid"})
        files = await app_at(session, installation.org_id, installation.plugin_digest, installation.app_name)
        if files is None:
            raise conflict("this version of the app cannot be read", extra={"code": "plugin_version_gone"})
        people.role_of_the_app(list(files.document["roles"]), body.role)
        if await people.is_in(session, installation.id, address):
            raise conflict(
                "this person already has access: they sign in again with a code sent to their address. To "
                "change their role, end their access and invite them again",
                extra={"code": "already_in_app"},
            )
        row, token = await people.invite(
            session,
            installation,
            address=address,
            display_name=mail.one_line(body.display_name or "") or None,
            role=body.role,
            invited_by=principal.user_id,
        )
        send = await mail.sender(session, organisation) if body.send_mail else None
        if send is not None:
            await people.check_mail_limit(session, installation)
        name = await manifest.app_name(session, installation)
        await _record(
            session,
            principal,
            "app.invitation.create",
            installation,
            email=address,
            role=body.role,
            mail=send is not None,
        )
    base = await org_base_url(organisation.slug, settings)
    # After `#`: the token reaches no server's log and no `Referer`.
    link = f"{base}/a/{organisation.slug}/{installation.slug}/join#{token}"
    answer = _invitation(row, principal.email)
    message = mail.invitation(language=installation.language, partner=organisation.name, app=name, link=link)
    await session.commit()
    mailed = await send(address, message) if send is not None else False
    return AppInvitationCreated(invitation=answer, link=link, mailed=mailed)


@router.delete(
    "/orgs/{org}/apps/{app}/invitations/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="revokeAppInvitation",
)
async def revoke_app_invitation(org: str, app: str, id: str, session: Db, principal: Me) -> Response:
    async with _customer(session, principal, org, app) as (_, installation):
        address = await people.revoke_invitation(session, installation.id, id)
        await _record(session, principal, "app.invitation.revoke", installation, email=address)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/orgs/{org}/apps/{app}/people/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="removeAppPerson",
)
async def remove_app_person(org: str, app: str, id: str, session: Db, principal: Me) -> Response:
    """Ends it all in one transaction, committed before the answer leaves."""
    async with _customer(session, principal, org, app) as (_, installation):
        user = await people.remove(session, installation.id, id)
        await _record(
            session, principal, "app.person.remove", installation, email=user.email, user_id=user.id
        )
        await session.flush()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
