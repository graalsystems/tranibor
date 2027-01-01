# SPDX-License-Identifier: Apache-2.0
"""The two ways into an app without an identity provider (S112-23, ADR 0392 §8): an invitation's link, then
a six-digit code by mail. Each opens a session of ONE installation, never a console one.

Nothing here tells who exists. Every refusal is the same; a code request does all its work after the answer;
a try at a code makes the same statements for a stranger as for a person."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Final

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection
from tranibor_core import utcnow
from tranibor_core.plugins import app_personal

from ... import audit
from ...browser_sessions import APP_PREFIX, app_session_value, open_app_session
from ...config import Settings
from ...db.models import (
    AppGrant,
    AppInstallation,
    AppInvitation,
    AppSignInCode,
    Organization,
    Project,
    User,
    UserSession,
)
from ...db.session import ALL_ORGS, get_sessionmaker, limit_to_organisations
from ...doors import door_claims
from ...errors import unprocessable
from ...logging import get_logger
from ...rbac import Principal
from ..confidential import ALL_PROJECTS
from . import mail
from .manifest import OpenApp, open_app
from .people import address_of, holds_address, token_digest

log = get_logger("tranibor.apps.sign_in")

CODE_TTL: Final = timedelta(minutes=10)
CODE_TRIES: Final = 5
#: The codes one person is sent in an hour, over all their apps: what a mailbox may receive.
CODES_AN_HOUR: Final = 3
#: The `code`s of the two refusals.
INVITATION_NOT_USABLE: Final = "invitation_not_usable"
CODE_NOT_USABLE: Final = "code_not_usable"


@dataclass(frozen=True, slots=True)
class SignedIn:
    app: OpenApp
    #: The signed value of the session: the cookie's, and after `cha_` the phone's bearer.
    value: str
    client: str

    @property
    def bearer(self) -> str:
        return APP_PREFIX + self.value


def _invitation_refused() -> Exception:
    return unprocessable("this link opens nothing any more", extra={"code": INVITATION_NOT_USABLE})


def _code_refused() -> Exception:
    return unprocessable("this code opens nothing: ask for a new one", extra={"code": CODE_NOT_USABLE})


def code_digest(row_id: str, code: str, settings: Settings) -> str:
    """Keyed by the instance's secret: six digits read in a copy of the database would be found at once."""
    message = f"app-sign-in-code:{row_id}:{code}".encode()
    return hmac.new(settings.session_secret.encode(), message, hashlib.sha256).hexdigest()


def _principal(user: User) -> Principal:
    """The person as the audit names them: no role of anything."""
    return Principal(user_id=user.id, email=user.email, kind="user")


async def _holder(
    session: AsyncSession, installation_id: str, address: str | None
) -> tuple[User, AppGrant] | None:
    """The person of this address who holds a live grant here, their grant held until the transaction ends,
    so that a removal comes wholly before or wholly after. One statement, whoever is asked for."""
    found = (
        await session.execute(
            select(User, AppGrant)
            .join(AppGrant, AppGrant.user_id == User.id)
            .where(
                AppGrant.installation_id == installation_id,
                AppGrant.ended_at.is_(None),
                User.is_service.is_(False),
                holds_address(address or ""),
            )
            .order_by((User.email == address).desc(), User.created_at, User.id)
            .limit(1)
            .with_for_update(of=AppGrant)
            .execution_options(**ALL_PROJECTS)
        )
    ).first()
    return (found[0], found[1]) if found else None


async def _one_at_a_time(session: AsyncSession, name: str) -> None:
    """Tries for one address queue until the transaction ends, a stranger's like a person's: the person's
    grant is locked, and tries sent together would else tell by their time who has one."""
    if session.get_bind().dialect.name == "postgresql":
        await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(name, 0))))


async def _account(session: AsyncSession, address: str, display_name: str | None) -> User:
    """The `users` row of an address, made when there is none."""
    query = select(User).where(holds_address(address)).order_by((User.email == address).desc(), User.id)
    found = (await session.execute(query.limit(1))).scalar_one_or_none()
    if found is not None:
        return found
    try:
        async with session.begin_nested():
            made = User(email=address, display_name=display_name or address.split("@", maxsplit=1)[0])
            session.add(made)
    except IntegrityError:  # the same address accepted another invitation at the same moment
        return (await session.execute(query.limit(1))).scalar_one()
    return made


async def _open(
    session: AsyncSession,
    found: OpenApp,
    user: User,
    *,
    client: str,
    device_name: str | None,
    request: HTTPConnection,
    settings: Settings,
) -> SignedIn:
    row: UserSession = await open_app_session(
        session,
        user,
        installation_id=found.installation.id,
        client=client,
        request=request,
        settings=settings,
    )
    row.client_name = mail.one_line(device_name or "")[:80] or None
    await session.flush()
    value = app_session_value(row, settings, door_claims(request, settings))
    return SignedIn(found, value, client)


async def join(
    session: AsyncSession,
    org: str,
    app: str,
    *,
    token: str,
    client: str,
    device_name: str | None,
    request: HTTPConnection,
    settings: Settings,
) -> SignedIn:
    """Accept an invitation: once, whoever comes twice. Every refusal is the same, and takes nothing."""
    found = await open_app(session, org, app)
    if found is None:
        raise _invitation_refused()
    installation = found.installation
    digest = token_digest(token)
    now = utcnow()
    taken = await session.execute(
        update(AppInvitation)
        .where(
            AppInvitation.token_sha256 == digest,
            AppInvitation.installation_id == installation.id,
            AppInvitation.accepted_at.is_(None),
            AppInvitation.revoked_at.is_(None),
            AppInvitation.expires_at > now,
            exists().where(AppInstallation.id == installation.id, AppInstallation.suspended_at.is_(None)),
        )
        .values(accepted_at=now)
        .execution_options(synchronize_session=False)
    )
    if getattr(taken, "rowcount", 0) != 1:
        raise _invitation_refused()
    invitation = (
        await session.execute(
            select(AppInvitation)
            .where(AppInvitation.token_sha256 == digest)
            .execution_options(populate_existing=True, **ALL_PROJECTS)
        )
    ).scalar_one()
    person = (
        await session.execute(
            select(Project.app_person_id)
            .where(Project.id == installation.project_id)
            .execution_options(**ALL_PROJECTS)
        )
    ).scalar_one_or_none()
    if person is not None:
        user = await _own_link(session, installation, invitation, person)
        signed = await _open(
            session, found, user, client=client, device_name=device_name, request=request, settings=settings
        )
        await audit.record(
            session,
            _principal(user),
            "app.join",
            org_id=installation.org_id,
            target_type="app_installation",
            target_id=installation.id,
            email=invitation.email,
        )
        return signed
    # The partner sees every link: one never opens the session of a person who is already in the app.
    if await _holder(session, installation.id, invitation.email) is not None:
        raise _invitation_refused()
    user = await _account(session, invitation.email, invitation.display_name)
    if user.is_service:
        raise _invitation_refused()
    session.add(
        AppGrant(
            org_id=installation.org_id,
            installation_id=installation.id,
            user_id=user.id,
            role=invitation.role,
            granted_by=invitation.invited_by,
        )
    )
    invitation.accepted_by = user.id
    signed = await _open(
        session, found, user, client=client, device_name=device_name, request=request, settings=settings
    )
    await audit.record(
        session,
        _principal(user),
        "app.join",
        org_id=installation.org_id,
        target_type="app_installation",
        target_id=installation.id,
        email=invitation.email,
        role=invitation.role,
    )
    return signed


async def _own_link(
    session: AsyncSession, installation: AppInstallation, invitation: AppInvitation, person: str
) -> User:
    """The person of a personal app, for a link they made themselves and no other (ADR 0401). No grant is
    made: the one they hold is required."""
    organisation = await session.get(Organization, installation.org_id)
    settings = organisation.settings if organisation is not None else None
    if invitation.invited_by != person or app_personal.personal_apps_of(settings) == app_personal.OFF:
        raise _invitation_refused()
    user = (
        await session.execute(
            select(User)
            .join(AppGrant, AppGrant.user_id == User.id)
            .where(
                AppGrant.installation_id == installation.id,
                AppGrant.user_id == person,
                AppGrant.ended_at.is_(None),
            )
            .with_for_update(of=AppGrant)
            .execution_options(**ALL_PROJECTS)
        )
    ).scalar_one_or_none()
    if user is None:
        raise _invitation_refused()
    invitation.accepted_by = user.id
    return user


async def sign_in(  # noqa: PLR0913 - the request's own fields, each named
    session: AsyncSession,
    org: str,
    app: str,
    *,
    email: str,
    code: str,
    client: str,
    device_name: str | None,
    request: HTTPConnection,
    settings: Settings,
) -> SignedIn:
    """Open a session with a code. **A refusal is committed here**, the try it spent with it."""
    found = await open_app(session, org, app)
    if found is None:
        raise _code_refused()
    installation = found.installation
    address = address_of(email)
    await _one_at_a_time(session, f"app-sign-in:{installation.id}:{address}")
    held = await _holder(session, installation.id, address)
    now = utcnow()
    live = (
        AppSignInCode.used_at.is_(None),
        AppSignInCode.expires_at > now,
        AppSignInCode.tries < CODE_TRIES,
    )
    row = (
        await session.execute(
            select(AppSignInCode)
            .where(
                AppSignInCode.installation_id == installation.id,
                AppSignInCode.user_id == (held[0].id if held else ""),
                *live,
            )
            .order_by(AppSignInCode.created_at.desc(), AppSignInCode.id.desc())
            .limit(1)
            .execution_options(**ALL_PROJECTS)
        )
    ).scalar_one_or_none()
    row_id = row.id if row is not None else ""
    # The try is counted before the code is read, in one statement: tries made at the same time queue on the
    # row, and the sixth finds nothing to count.
    counted = await session.execute(
        update(AppSignInCode)
        .where(AppSignInCode.id == row_id, *live)
        .values(tries=AppSignInCode.tries + 1)
        .execution_options(synchronize_session=False)
    )
    expected = row.code_sha256 if row is not None else code_digest("", "", settings)
    right = hmac.compare_digest(code_digest(row_id, code, settings), expected)
    if right and held is not None and getattr(counted, "rowcount", 0) == 1:
        used = await session.execute(
            update(AppSignInCode)
            .where(AppSignInCode.id == row_id, AppSignInCode.used_at.is_(None))
            .values(used_at=now)
            .execution_options(synchronize_session=False)
        )
        if getattr(used, "rowcount", 0) == 1:
            user = held[0]
            signed = await _open(
                session,
                found,
                user,
                client=client,
                device_name=device_name,
                request=request,
                settings=settings,
            )
            await audit.record(
                session,
                _principal(user),
                "app.sign_in",
                org_id=installation.org_id,
                target_type="app_installation",
                target_id=installation.id,
                email=address,
            )
            return signed
    await audit.record(
        session,
        None,
        "app.sign_in_refused",
        org_id=installation.org_id,
        target_type="app_installation",
        target_id=installation.id,
        email=address or "(not an address)",
    )
    await session.commit()
    raise _code_refused()


async def send_code(org: str, app: str, email: str, settings: Settings) -> None:
    """What a code request does, after its answer has left: its time and its failures say nothing. Nothing
    is sent but to a person who holds a grant of this app."""
    try:
        await _send_code(org, app, email, settings)
    except Exception as error:  # nobody waits for this; an error's text may hold the address
        log.warning("apps.code_not_sent", error=type(error).__name__)


async def _send_code(org: str, app: str, email: str, settings: Settings) -> None:
    address = address_of(email)
    if address is None:
        return
    async with get_sessionmaker()() as session:
        await limit_to_organisations(session, ALL_ORGS)
        found = await open_app(session, org, app)
        if found is None:
            return
        held = await _holder(session, found.installation.id, address)
        if held is None:
            return
        user = held[0]
        send = await mail.sender(session, found.organisation)
        if send is None:
            log.warning("apps.no_mail_connector", org=found.organisation.slug)
            return
        now = utcnow()
        # One request of a person at a time: the count and the single live code hold under two at once.
        await session.execute(select(User.id).where(User.id == user.id).with_for_update(key_share=True))
        await session.execute(
            delete(AppSignInCode)
            .where(AppSignInCode.user_id == user.id, AppSignInCode.created_at < now - timedelta(days=1))
            .execution_options(synchronize_session=False)
        )
        sent = (
            await session.execute(
                select(func.count(AppSignInCode.id))
                .where(AppSignInCode.user_id == user.id, AppSignInCode.created_at > now - timedelta(hours=1))
                .execution_options(**ALL_PROJECTS)
            )
        ).scalar_one()
        if sent >= CODES_AN_HOUR:
            await session.commit()
            return
        await session.execute(
            update(AppSignInCode)
            .where(
                AppSignInCode.installation_id == found.installation.id,
                AppSignInCode.user_id == user.id,
                AppSignInCode.used_at.is_(None),
            )
            .values(used_at=now)
            .execution_options(synchronize_session=False)
        )
        code = f"{secrets.randbelow(1_000_000):06d}"
        row = AppSignInCode(
            org_id=found.installation.org_id,
            installation_id=found.installation.id,
            user_id=user.id,
            code_sha256="",
            expires_at=now + CODE_TTL,
        )
        session.add(row)
        await session.flush()
        row.code_sha256 = code_digest(row.id, code, settings)
        message = mail.sign_in_code(
            language=found.installation.language,
            partner=found.organisation.name,
            app=found.name,
            code=code,
        )
        # To the address the account holds, never to the one that was typed.
        to = user.email.strip()
        await session.commit()
    await send(to, message)
