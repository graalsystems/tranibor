# SPDX-License-Identifier: Apache-2.0
"""Who opens one customer's app (S112-23): their addresses, the invitations, the list and the removal.

**The database hides most of this from an administrator** (`user_sessions` and `push_subscriptions` are
written by their owner or the platform; `users` is read by whoever shares an organisation with the person, and
a person of an app holds no membership). Each gesture here is therefore made in the platform's scope, after
the caller's right was checked, and every statement names this installation or ids read from its grants."""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ...browser_sessions import APP_KIND
from ...db.models import (
    AppDevice,
    AppGrant,
    AppInstallation,
    AppInvitation,
    AppSignInCode,
    AuditLog,
    Membership,
    Project,
    PushSubscription,
    User,
    UserSession,
)
from ...errors import ApiError, conflict, not_found, unprocessable
from ...extensions import GestureRequest, check_gesture
from ...rbac import Principal
from ..confidential import ALL_PROJECTS
from ..user_admin import RETIRED_DOMAIN

INVITATION_TTL: Final = timedelta(days=7)
#: The invitation mails one installation may send in an hour (S112-24): a link given without mail is not
#: counted. An installation's own limit is not an organisation's: a new customer starts at nothing.
MAILS_AN_HOUR: Final = 30
TOKEN_BYTES: Final = 32
#: ASCII only, and no character that separates two recipients (the mailer splits on commas): two addresses
#: that look alike can then not be two accounts.
_ADDRESS: Final = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-z0-9-]+(?:\.[a-z0-9-]+)+")


def address_of(raw: str) -> str | None:
    """`raw` as the instance holds an address, trimmed and in lower case; `None` when it is not one."""
    trimmed = raw.strip()
    if not trimmed.isascii():
        return None
    address = trimmed.lower()
    if len(address) > 254 or not _ADDRESS.fullmatch(address) or address.endswith(f"@{RETIRED_DOMAIN}"):
        return None
    return address


def holds_address(address: str) -> Any:
    """The `users` rows of an address: an older row may hold capitals or spaces."""
    return func.lower(func.trim(User.email)) == address


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def is_in(session: AsyncSession, installation_id: str, address: str) -> bool:
    """Whether a person of this address holds a live grant. The inviter is given the link of an invitation:
    one for such a person would let them act as that person (ADR 0392, point 8)."""
    found = await session.execute(
        select(AppGrant.id)
        .join(User, User.id == AppGrant.user_id)
        .where(
            AppGrant.installation_id == installation_id,
            AppGrant.ended_at.is_(None),
            holds_address(address),
        )
        .limit(1)
    )
    return found.first() is not None


async def invite(
    session: AsyncSession,
    installation: AppInstallation,
    *,
    address: str,
    display_name: str | None,
    role: str,
    by: Principal,
    org: str,
) -> tuple[AppInvitation, str]:
    """A new invitation, and its token, given once. The former ones of this address end. The caller holds
    the installation's row, so two invitations of one address do not both stand.

    An invitation is a way into a customer's data, for whoever holds the address: the gesture
    `app.person.invite` is played first, here, so that no door writes one without it."""
    mine = select(Project.app_person_id).where(Project.id == installation.project_id)
    if (await session.execute(mine.execution_options(**ALL_PROJECTS))).scalar() is not None:
        raise conflict(
            "this is one person's own app, which is used with their account: nobody else is invited to it",
            extra={"code": "personal_app"},
        )
    ever = select(exists().where(AppGrant.installation_id == installation.id))
    joined = bool((await session.execute(ever.execution_options(**ALL_PROJECTS))).scalar())
    target = {"app": installation.slug, "address": address, "role": role, "first": not joined}
    await check_gesture(session, GestureRequest("app.person.invite", org, by, target))
    now = utcnow()
    await revoke_waiting(session, installation.id, address)
    token = secrets.token_urlsafe(TOKEN_BYTES)
    row = AppInvitation(
        org_id=installation.org_id,
        installation_id=installation.id,
        email=address,
        display_name=display_name,
        role=role,
        token_sha256=token_digest(token),
        expires_at=now + INVITATION_TTL,
        invited_by=by.user_id,
    )
    session.add(row)
    await session.flush()
    return row, token


async def check_mail_limit(session: AsyncSession, installation: AppInstallation) -> None:
    """429 when the customer's mails of the last hour are used up. A mailed invitation is an
    `app.invitation.create` whose payload says `mail`. The caller holds the installation's row, so two
    requests do not both take the last one, and is in `in_platform_scope`."""
    created = await session.execute(
        select(AuditLog.payload).where(
            AuditLog.org_id == installation.org_id,
            AuditLog.action == "app.invitation.create",
            AuditLog.target_id == installation.id,
            AuditLog.ts > utcnow() - timedelta(hours=1),
        )
    )
    if sum(1 for payload in created.scalars() if (payload or {}).get("mail")) >= MAILS_AN_HOUR:
        raise ApiError(
            429,
            "Too many requests",
            f"{MAILS_AN_HOUR} invitation mails were sent for this customer in the last hour: try later, or "
            "invite without the mail and send the link yourself",
            retry_after=3600,
            extra={"code": "too_many_invitation_mails"},
        )


async def revoke_waiting(session: AsyncSession, installation_id: str, address: str) -> None:
    await session.execute(
        update(AppInvitation)
        .where(
            AppInvitation.installation_id == installation_id,
            AppInvitation.email == address,
            AppInvitation.accepted_at.is_(None),
            AppInvitation.revoked_at.is_(None),
        )
        .values(revoked_at=utcnow())
        .execution_options(synchronize_session=False)
    )


@dataclass(frozen=True, slots=True)
class Person:
    grant: AppGrant
    user: User
    last_seen_at: datetime | None
    phone: bool
    #: The name this customer's administrator may read (`names`).
    display_name: str | None


async def listed(
    session: AsyncSession, installation_id: str
) -> tuple[list[Person], Sequence[tuple[AppInvitation, str | None]]]:
    """Who holds a live grant, and the invitations that wait, each with who sent it."""
    held = (
        await session.execute(
            select(AppGrant, User)
            .join(User, User.id == AppGrant.user_id)
            .where(AppGrant.installation_id == installation_id, AppGrant.ended_at.is_(None))
            .order_by(AppGrant.role, User.email, AppGrant.id)
            .execution_options(**ALL_PROJECTS)
        )
    ).all()
    ids = [grant.user_id for grant, _ in held]
    seen = dict(
        (
            await session.execute(
                select(UserSession.user_id, func.max(UserSession.last_seen_at))
                .where(
                    UserSession.app_installation_id == installation_id,
                    UserSession.kind == APP_KIND,
                    UserSession.user_id.in_(ids),
                )
                .group_by(UserSession.user_id)
            )
        )
        .tuples()
        .all()
    )
    phones = set(
        (
            await session.execute(
                select(AppDevice.user_id)
                # A session ended elsewhere leaves its phone's row behind: live sessions only.
                .join(UserSession, UserSession.id == AppDevice.session_id)
                .where(
                    AppDevice.installation_id == installation_id,
                    AppDevice.user_id.in_(ids),
                    UserSession.revoked_at.is_(None),
                    UserSession.expires_at > utcnow(),
                    or_(UserSession.idle_expires_at.is_(None), UserSession.idle_expires_at > utcnow()),
                )
                .execution_options(**ALL_PROJECTS)
            )
        ).scalars()
    )
    waiting = (
        await session.execute(
            select(AppInvitation, User.email)
            .outerjoin(User, User.id == AppInvitation.invited_by)
            .where(
                AppInvitation.installation_id == installation_id,
                AppInvitation.accepted_at.is_(None),
                AppInvitation.revoked_at.is_(None),
                AppInvitation.expires_at > utcnow(),
            )
            .order_by(AppInvitation.email, AppInvitation.id)
            .execution_options(**ALL_PROJECTS)
        )
    ).all()
    called = await names(session, installation_id, [user for _, user in held])
    people = [
        Person(grant, user, seen.get(grant.user_id), grant.user_id in phones, called.get(grant.user_id))
        for grant, user in held
    ]
    return people, [(invitation, sender) for invitation, sender in waiting]


async def names(session: AsyncSession, installation_id: str, users: Sequence[User]) -> dict[str, str]:
    """What to call each person. An account is the instance's: its name may be the one another organisation
    knows the person by. It is shown when they are a member of this organisation; else the name given in the
    invitation they accepted here; else nothing, unless the account's name says no more than the address
    (what an invitation without a name makes)."""
    if not users:
        return {}
    ids = [user.id for user in users]
    members = set(
        (
            await session.execute(
                select(Membership.user_id)
                .join(AppInstallation, AppInstallation.org_id == Membership.org_id)
                .where(AppInstallation.id == installation_id, Membership.user_id.in_(ids))
                .execution_options(**ALL_PROJECTS)
            )
        ).scalars()
    )
    accepted = await session.execute(
        select(AppInvitation.accepted_by, AppInvitation.display_name)
        .where(AppInvitation.installation_id == installation_id, AppInvitation.accepted_by.in_(ids))
        .order_by(AppInvitation.accepted_at, AppInvitation.id)
        .execution_options(**ALL_PROJECTS)
    )
    given = dict(accepted.tuples().all())  # the latest accepted wins
    names: dict[str, str] = {}
    name: str | None
    for user in users:
        if user.id in members:
            name = user.display_name
        elif given.get(user.id):
            name = given[user.id]
        else:
            name = user.display_name if user.display_name == user.email.split("@")[0] else None
        if name:
            names[user.id] = name
    return names


async def revoke_invitation(session: AsyncSession, installation_id: str, invitation_id: str) -> str:
    """End an invitation that waits; its address. 404 for any other."""
    row = (
        await session.execute(
            select(AppInvitation)
            .where(AppInvitation.id == invitation_id, AppInvitation.installation_id == installation_id)
            .execution_options(**ALL_PROJECTS)
        )
    ).scalar_one_or_none()
    ended = 0
    if row is not None:
        result = await session.execute(
            update(AppInvitation)
            .where(
                AppInvitation.id == row.id,
                AppInvitation.accepted_at.is_(None),
                AppInvitation.revoked_at.is_(None),
            )
            .values(revoked_at=utcnow())
            .execution_options(synchronize_session=False)
        )
        ended = int(getattr(result, "rowcount", 0) or 0)
    if row is None or not ended:
        raise not_found("Invitation", invitation_id)
    return row.email


async def _every_row(session: AsyncSession, statement: Any, expected: int) -> None:
    """A policy that refuses a write says nothing: the number of rows touched is read."""
    result = await session.execute(statement.execution_options(synchronize_session=False))
    touched = int(getattr(result, "rowcount", 0) or 0)
    if touched < expected:
        raise ApiError(500, "Internal error", "the person's access could not be ended: nothing was changed")


async def remove(session: AsyncSession, installation_id: str, grant_id: str) -> User:
    """End one person's access to this app: the grant, then their sessions of it, its devices and its
    notifications, and what would let them back in (a waiting invitation, a live code). Their other apps and
    the console are not touched. One transaction, the caller's."""
    found = (
        await session.execute(
            select(AppGrant, User)
            .join(User, User.id == AppGrant.user_id)
            .where(
                AppGrant.id == grant_id,
                AppGrant.installation_id == installation_id,
                AppGrant.ended_at.is_(None),
            )
            .execution_options(**ALL_PROJECTS)
        )
    ).one_or_none()
    if found is None:
        raise not_found("Person", grant_id)
    grant, user = found
    # In the order `join` takes its locks (the invitation, then the grant): neither waits on the other.
    await revoke_waiting(session, installation_id, user.email.strip().lower())
    ended = await session.execute(
        update(AppGrant)
        .where(AppGrant.id == grant.id, AppGrant.ended_at.is_(None))
        .values(ended_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    if not getattr(ended, "rowcount", 0):
        raise not_found("Person", grant_id)
    sessions = list(
        (
            await session.execute(
                select(UserSession.id).where(
                    UserSession.user_id == user.id,
                    UserSession.app_installation_id == installation_id,
                    UserSession.kind == APP_KIND,
                    UserSession.revoked_at.is_(None),
                )
            )
        ).scalars()
    )
    await _every_row(
        session,
        update(UserSession).where(UserSession.id.in_(sessions)).values(revoked_at=utcnow()),
        len(sessions),
    )
    for model in (PushSubscription, AppDevice, AppSignInCode):
        theirs = (model.user_id == user.id) & (model.installation_id == installation_id)
        held = list(
            (
                await session.execute(select(model.id).where(theirs).execution_options(**ALL_PROJECTS))
            ).scalars()
        )
        await _every_row(session, delete(model).where(model.id.in_(held)), len(held))
    return user


def role_of_the_app(roles: Sequence[str], role: str) -> None:
    if role not in roles:
        raise unprocessable(
            f"the app has no role `{role[:64]}`: it has {', '.join(sorted(roles))}",
            extra={"code": "unknown_role"},
        )
