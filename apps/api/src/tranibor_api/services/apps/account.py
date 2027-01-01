# SPDX-License-Identifier: Apache-2.0
"""What a person of an app is told of their account (S112-45): their address and role, where they are
signed in, who else can read this customer's data, and who took a copy of it.

**Names, never addresses**, but the person's own. Two kinds of people read: those of the partner, who hold a
role on this project or administer the organisation, and the other people of the app. The second are named
with their role and since when, those who were removed too: an administrator with no role could otherwise
invite an address of their own, read the customer through the app, and leave nothing for the customer to see.
An export needs no role on the project either: it is named too, long after its archive is gone.
"""

from __future__ import annotations

from typing import Any, Final

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role
from tranibor_core import utcnow

from ... import edition
from ...app_sessions import AppContext
from ...browser_sessions import APP_KIND
from ...db.models import AppExport, AppGrant, Membership, Organization, User, UserSession
from ...db.session import in_platform_scope, without_the_project_wall
from . import manifest, people

ATTRIBUTION_FEATURE: Final = "app_attribution"
COPIES: Final = 50
_RUNS_ON: Final = {
    "en": "Runs on Tranibor",
    "fr": "Fonctionne avec Tranibor",  # lang: fr-ok
}


def _name(display_name: str | None) -> str:
    """The name shown; empty when the account has none, or only an address."""
    name = (display_name or "").strip()
    return "" if "@" in name else name


async def _partner_people(session: AsyncSession, ctx: AppContext, org_id: str) -> list[str]:
    """Those of the partner who can read this customer. The administrators' memberships belong to no project,
    which the wall hides: this read, and only it, is made without it, and answers names."""
    # A project opened to its organisation is read by its roles too (ADR 0372).
    others = (
        Membership.role == str(Role.ORG_ADMIN)
        if ctx.project.confidential
        else Membership.role != str(Role.MEMBER)
    )
    wanted = or_(
        Membership.project_id == ctx.project_id,
        and_(Membership.project_id.is_(None), others),
    )
    async with without_the_project_wall(session, "who_administers_the_organisation"):
        found = await session.execute(
            select(User.id, User.display_name)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.org_id == org_id, wanted)
        )
        people = {user_id: _name(display_name) for user_id, display_name in found.tuples()}
    return sorted(people.values(), key=str.casefold)


async def _copies(session: AsyncSession, installation_id: str) -> list[dict[str, Any]]:
    """The exports asked for, the last ones first. Who asks administers the organisation, or did: a person the
    project wall hides, named here from the ids of this installation's exports alone."""
    found = await session.execute(
        select(AppExport.asked_by, AppExport.asked_at)
        .where(AppExport.installation_id == installation_id, AppExport.status != "failed")
        .order_by(AppExport.asked_at.desc(), AppExport.id)
        .limit(COPIES)
    )
    asked = list(found.tuples())
    wanted = {user_id for user_id, _ in asked if user_id is not None}
    async with (
        without_the_project_wall(session, "who_administers_the_organisation"),
        in_platform_scope(session),  # one who left the organisation since is still named
    ):
        named = await session.execute(select(User.id, User.display_name).where(User.id.in_(wanted)))
        names = {user_id: _name(display_name) for user_id, display_name in named.tuples()}
    return [{"name": names.get(user_id or "", ""), "at": at} for user_id, at in asked]


async def _attribution(ctx: AppContext) -> str | None:
    """The line at the foot of the account screen: what the app runs on. An edition that declares the feature
    `app_attribution` puts there what the organisation's theme says (`footer.text`), or nothing (S112-67)."""
    if ATTRIBUTION_FEATURE not in edition.features():
        return _RUNS_ON.get(ctx.installation.language, _RUNS_ON["en"])
    theme = await manifest.organisation_theme(ctx.org_slug)
    footer = (theme or {}).get("footer") or {}
    return str(footer.get("text") or "").strip() or None


async def read(session: AsyncSession, ctx: AppContext) -> dict[str, Any]:
    """`MyAppAccount` of the contract."""
    org_id, installation_id = ctx.installation.org_id, ctx.installation.id
    user_id, now = ctx.principal.user_id, utcnow()
    sessions = (
        await session.execute(
            select(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.kind == APP_KIND,
                UserSession.app_installation_id == installation_id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > now,
                or_(UserSession.idle_expires_at.is_(None), UserSession.idle_expires_at > now),
            )
            .order_by(UserSession.created_at.desc(), UserSession.id)
        )
    ).scalars()
    mine = [
        {
            "id": row.id,
            "current": row.id == ctx.principal.session_id,
            "name": row.client_name,
            "opened_at": row.created_at,
            "last_seen_at": row.last_seen_at,
        }
        for row in sessions
    ]
    organisation = (
        await session.execute(select(Organization.name).where(Organization.id == org_id))
    ).scalar_one()
    # A person's own app (ADR 0401): no role but theirs can be given there, so nobody else reads it.
    theirs = [] if ctx.project.app_person_id else await _partner_people(session, ctx, org_id)
    # A person of an app shares no organisation with anybody, so the database shows them no other account:
    # read in the platform's scope, and only of those this installation was given to.
    async with in_platform_scope(session):
        found = await session.execute(
            select(AppGrant, User)
            .join(User, User.id == AppGrant.user_id)
            .where(AppGrant.installation_id == installation_id, AppGrant.user_id != user_id)
            .order_by(AppGrant.created_at, AppGrant.id)
        )
        granted = found.tuples().all()
        # An account is the instance's: only the name this organisation knows the person by.
        called = await people.names(session, installation_id, [user for _, user in granted])
        others = [
            {
                "name": _name(called.get(user.id)),
                "role": grant.role,
                "since": grant.created_at,
                "until": grant.ended_at,
            }
            for grant, user in granted
        ]
    copies = await _copies(session, installation_id)
    return {
        "email": ctx.principal.email,
        "display_name": _name(ctx.principal.display_name) or None,
        "role": ctx.role,
        "sessions": mine,
        "partner": {"name": organisation, "people": theirs},
        "others": others,
        "copies": copies,
        "attribution": await _attribution(ctx),
    }
