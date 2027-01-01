# SPDX-License-Identifier: Apache-2.0
"""What a member does with their own apps (ADR 0401): what is offered, what theirs may read and do, the move
to a newer version by their own gesture, and the link for their own phone. The person is always the caller."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.plugins import app_personal

from ... import audit
from ...config import Settings
from ...db.models import AppGrant, AppInstallation, AppInvitation, Organization, OrgPlugin, Project, User
from ...db.session import in_platform_scope
from ...errors import conflict
from ...rbac import Principal
from .. import confidential
from ..organisations import organisation_by_slug
from ..plugin_files import AppFiles, app_at
from . import installations, people, rollouts
from .addresses import app_url

#: The link to the person's own phone works once, this long.
PHONE_LINK_TTL: Final = timedelta(minutes=15)


@dataclass(frozen=True, slots=True)
class Offer:
    plugin: str
    app: str
    version: str
    document: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Newer:
    version: str
    digest: str
    #: What it asks that the person did not agree to.
    adds: list[str]
    document: dict[str, Any]


def _personal(files: AppFiles | None) -> bool:
    return (
        files is not None
        and app_personal.is_personal(files.document)
        and len(files.document.get("roles") or {}) == 1
    )


async def offers(session: AsyncSession, org_id: str) -> list[Offer]:
    """The apps of the organisation a member may install for themselves."""
    rows = (
        await session.execute(select(OrgPlugin).where(OrgPlugin.org_id == org_id).order_by(OrgPlugin.name))
    ).scalars()
    found: list[Offer] = []
    for row in list(rows):
        for name in sorted((row.contents or {}).get("apps") or []):
            files = await app_at(session, org_id, row.digest, str(name))
            if _personal(files):
                assert files is not None
                found.append(Offer(row.name, str(name), row.version, dict(files.document)))
    return found


async def listed(
    session: AsyncSession, principal: Principal, org: str
) -> tuple[Organization, list[Offer], list[AppInstallation]]:
    """What the organisation offers (nothing when it turned personal apps off) and what the caller holds."""
    organisation = await organisation_by_slug(session, org)
    await installations.require_member(session, principal, organisation)
    on = app_personal.personal_apps_of(organisation.settings) != app_personal.OFF
    offered = await offers(session, organisation.id) if on else []
    async with confidential.unfiltered(session):
        mine = (
            await session.execute(
                select(AppInstallation)
                .join(Project, Project.id == AppInstallation.project_id)
                .where(AppInstallation.org_id == organisation.id, Project.app_person_id == principal.user_id)
                .order_by(AppInstallation.slug)
            )
        ).scalars()
    return organisation, offered, list(mine)


async def newer(session: AsyncSession, row: AppInstallation, project: Project) -> Newer | None:
    """The version installed in the organisation, when the person's app is on another one."""
    plugin = (
        await session.execute(
            select(OrgPlugin).where(OrgPlugin.org_id == row.org_id, OrgPlugin.name == row.plugin)
        )
    ).scalar_one_or_none()
    if plugin is None or plugin.digest == row.plugin_digest:
        return None
    files = await app_at(session, row.org_id, plugin.digest, row.app_name)
    if not _personal(files):
        return None
    assert files is not None
    adds = app_personal.beyond(project.app_agreed or {}, files.document)
    return Newer(plugin.version, plugin.digest, adds, dict(files.document))


async def move(
    session: AsyncSession, principal: Principal, org: str, app: str, digest: str
) -> AppInstallation:
    """The person takes the version they were shown: `digest` names it, so that what they agree to is what
    they read."""
    found = await installations.own(session, principal, org, app)
    organisation = await organisation_by_slug(session, org)
    installations.refuse_when_off(organisation)
    async with confidential.unfiltered(session):
        row = (
            await session.execute(
                select(AppInstallation)
                .where(AppInstallation.id == found.id)
                .with_for_update(key_share=True)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        project = (
            await session.execute(select(Project).where(Project.id == row.project_id).with_for_update())
        ).scalar_one()
        there = await newer(session, row, project)
        if there is None:
            raise conflict("there is no newer version of this app", extra={"code": "no_newer_version"})
        if there.digest != digest:
            raise conflict(
                "another version is installed than the one you were shown: read it again",
                extra={"code": "version_changed"},
            )
        former = row.plugin_version
        refused = ("this version cannot be taken", "version_refused")
        await rollouts.take_version(
            session, principal, organisation, project, row, there.digest, refused=refused
        )
        project.app_agreed = app_personal.agreement(there.document)
        (role,) = there.document["roles"]
        async with in_platform_scope(session):
            grants = await session.execute(
                select(AppGrant).where(AppGrant.installation_id == row.id, AppGrant.ended_at.is_(None))
            )
            for grant in grants.scalars():
                grant.role = role
        await installations.refresh(session, row)
        await audit.record(
            session,
            principal,
            "app.update_version",
            org_id=row.org_id,
            target_type="app_installation",
            target_id=row.id,
            from_version=former,
            to_version=row.plugin_version,
            added=there.adds,
        )
    return row


async def phone_link(
    session: AsyncSession, principal: Principal, org: str, app: str, settings: Settings
) -> tuple[str, datetime]:
    """A link that opens a session of the person's own app, once, for them. The former one ends."""
    row = await installations.own(session, principal, org, app)
    organisation = await organisation_by_slug(session, org)
    installations.refuse_when_off(organisation)
    if row.suspended_at is not None:
        raise conflict("this app is suspended: nobody can join it", extra={"code": "app_suspended"})
    async with confidential.unfiltered(session), in_platform_scope(session):
        user = await session.get(User, principal.user_id)
        grant = (
            await session.execute(
                select(AppGrant).where(
                    AppGrant.installation_id == row.id,
                    AppGrant.user_id == principal.user_id,
                    AppGrant.ended_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        address = people.address_of(user.email) if user is not None else None
        if grant is None or address is None:
            raise conflict("your access to this app has ended", extra={"code": "grant_ended"})
        await people.revoke_waiting(session, row.id, address)
        token = secrets.token_urlsafe(people.TOKEN_BYTES)
        expires_at = utcnow() + PHONE_LINK_TTL
        session.add(
            AppInvitation(
                org_id=row.org_id,
                installation_id=row.id,
                email=address,
                role=grant.role,
                token_sha256=people.token_digest(token),
                expires_at=expires_at,
                invited_by=principal.user_id,
            )
        )
        await audit.record(
            session,
            principal,
            "app.phone_link",
            org_id=row.org_id,
            target_type="app_installation",
            target_id=row.id,
        )
    return f"{await app_url(organisation.slug, row.slug, 'join', settings)}#{token}", expires_at
