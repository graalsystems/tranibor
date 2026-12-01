# SPDX-License-Identifier: Apache-2.0
"""Which assistant answers a discussion about something, and opening or resuming it (ADR 0236, S63-51).

`POST /me/conversations` names what the discussion is about and never an assistant. The assistant is
resolved here, in this order, the first that holds:

1. the administrator's default for that scope (ADR 0230 section 4, `assistant_defaults`), when its
   installation is ready and the person is in its audience;
2. the house assistant (the bundled plugin `ask`), when ready and the person is in its audience;
3. the first ready assistant of the person's audience;
4. none: an honest empty state, the problem code `no_assistant_available`.

A default that is not ready or whose audience excludes the person is skipped, never answered with another
person's assistant. `reuse: latest_open` returns the person's latest discussion with the same focus and the
same assistant that was active in the last 24 hours, instead of opening another.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..db.models import AgentSessionRecord, AssistantInstallation, Organization
from ..errors import ApiError, not_found, unprocessable
from ..rbac import Permission, Principal
from ..schemas.assistants import ConversationScope
from . import assistants
from .assistant_access import holds
from .assistant_conversations import open_assistant_conversation
from .assistant_defaults import defaults_of
from .conversation_scope import resolve_scope
from .organisations import organisation_by_slug

#: The installation of the bundled plugin `plugins/ask` (ADR 0236 point 1).
HOUSE_PLUGIN = "ask"
NO_ASSISTANT = "no_assistant_available"
REUSE_WINDOW = timedelta(hours=24)


def no_assistant(org: str) -> ApiError:
    detail = f"no assistant is available to you in {org}: ask its administrator to start one for you"
    return ApiError(
        409,
        "No assistant available",
        detail,
        errors=[{"code": NO_ASSISTANT, "msg": detail}],
        extra={"code": NO_ASSISTANT},
    )


async def _usable(session: AsyncSession, row: AssistantInstallation) -> bool:
    status, _items = await assistants.refresh(session, row)
    return status == assistants.READY


async def resolve_assistant(
    session: AsyncSession, principal: Principal, organisation: Organization, kind: str
) -> AssistantInstallation:
    """The installation that answers a discussion about `kind`; 409 `no_assistant_available` when none."""
    rows = [
        r
        for r in await assistants.installations(session, organisation.id)
        if holds(principal, Permission.ASSISTANT_USE, organisation.slug, r)
    ]
    chosen = getattr(defaults_of(organisation), kind, None)
    for wanted in (
        [r for r in rows if r.slug == chosen],
        [r for r in rows if r.plugin == HOUSE_PLUGIN],
        rows,
    ):
        for row in wanted:
            if await _usable(session, row):
                return row
    raise no_assistant(organisation.slug)


async def _organisation(
    session: AsyncSession, principal: Principal, wanted: str | None, about: ConversationScope | None
) -> Organization:
    slug = wanted
    if slug is None and about is not None and about.kind == "project" and about.ref and ":" in about.ref:
        slug = about.ref.split(":", 1)[0]
    if slug is None:
        if len(principal.org_roles) != 1:
            raise unprocessable("`org` is required: the person belongs to several organisations or none")
        slug = next(iter(principal.org_roles))
    if slug not in principal.org_roles:
        raise not_found("Organisation", slug)
    return await organisation_by_slug(session, slug)


async def latest_open(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    row: AssistantInstallation,
    kind: str,
    ref: str | None,
) -> AgentSessionRecord | None:
    """The person's latest open discussion with `row` about the same thing, active in the last 24 hours."""
    active = func.coalesce(AgentSessionRecord.last_activity_at, AgentSessionRecord.created_at)
    query = (
        select(AgentSessionRecord)
        .where(
            AgentSessionRecord.kind == "conversation",
            AgentSessionRecord.user_id == principal.user_id,
            AgentSessionRecord.org_id == organisation.id,
            AgentSessionRecord.installation_id == row.id,
            AgentSessionRecord.scope_kind == kind,
            AgentSessionRecord.status.in_(("open", "idle")),
            active >= utcnow() - REUSE_WINDOW,
        )
        .order_by(active.desc())
        .limit(1)
    )
    query = query.where(
        AgentSessionRecord.scope_ref.is_(None) if ref is None else AgentSessionRecord.scope_ref == ref
    )
    return (await session.execute(query)).scalar_one_or_none()


async def open_about(
    session: AsyncSession,
    principal: Principal,
    org: str | None,
    about: ConversationScope | None,
    reuse: str | None,
) -> tuple[AgentSessionRecord, bool]:
    """The discussion about `about` (everything when absent): `(record, reused)`."""
    organisation = await _organisation(session, principal, org, about)
    kind, ref = await resolve_scope(session, principal, organisation, about)
    row = await resolve_assistant(session, principal, organisation, kind)
    if reuse == "latest_open":
        found = await latest_open(session, principal, organisation, row, kind, ref)
        if found is not None:
            return found, True
    return await open_assistant_conversation(
        session, principal, organisation.slug, row.slug, None, about
    ), False
