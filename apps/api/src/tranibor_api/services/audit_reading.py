# SPDX-License-Identifier: Apache-2.0
"""Reading the audit log: what a principal may read, one page of it, and one entry (ADR 0276, ADR 0357).

The list (`GET /audit`), the entry (`GET /audit/{id}`) and the export (`GET /audit/export`) share ONE rule,
`audit_access`, so that an entry the list does not show is an entry the page cannot open: a 404, never a
403, so that the existence of another organisation's trace is not revealed.

Two reads, never one. The entries of the organisations the principal may audit are read in the request's
own scope, under row-level security. Platform entries (`org_id IS NULL`) are invisible there, so they are
read by a second query, the only one run in the platform scope, whose `where` is `AuditAccess.platform_rows`
and starts with `org_id IS NULL` whoever asks: that scope never widens what is read of an organisation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..audit_chain import entry_integrity
from ..db.models import AuditLog, Membership, Organization, User
from ..db.session import in_platform_scope
from ..errors import forbidden, not_found
from ..keyset import encode_cursor, keyset_page
from ..rbac import Permission, Principal
from ..schemas import AuditEntry, AuditEntryDetail, AuditEntryIntegrity, PageMeta
from .audit_personal import attributable_to, masked

#: The only platform entries an organisation's auditor reads, and only about its members.
SIGN_IN_ACTIONS = ("auth.login", "auth.logout", "auth.reauthenticate")
#: The keys of a payload the search reads besides the entry's own columns.
SEARCHED_KEYS = ("name", "slug", "connector", "operation", "project")
#: How far back a search goes when no `since` is given: `ILIKE` over text and JSON reads every row in its
#: window, so the window is what bounds it (ADR 0357).
SEARCH_WINDOW = timedelta(days=90)

#: A row as the queries select it: the entry, the organisation's slug, the actor's e-mail and name.
Row = tuple[AuditLog, str | None, str | None, str | None]


def like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@dataclass(frozen=True)
class AuditAccess:
    """What one principal may read of the log."""

    #: The organisations whose audit the principal may read (`audit:read`), by id.
    org_ids: tuple[str, ...]
    #: A platform administrator (`deps.require_platform_admin`), who reads the whole platform chain.
    platform_admin: bool
    #: The user id of who reads: no answer tells them who made somebody else's personal gesture (ADR 0359).
    reader: str

    def organisation_rows(self) -> ColumnElement[bool]:
        return AuditLog.org_id.in_(self.org_ids)

    def platform_rows(self) -> ColumnElement[bool]:
        """The platform entries the principal may read. Without the platform's right: the sign-ins of the
        members of the organisations they audit, each from the day that person became a member, so that
        adding someone to an organisation does not open what they did before."""
        if self.platform_admin:
            return AuditLog.org_id.is_(None)
        about_a_member = exists(
            select(Membership.id).where(
                Membership.org_id.in_(self.org_ids),
                AuditLog.ts >= Membership.created_at,
                or_(
                    and_(AuditLog.target_type == "user", AuditLog.target_id == Membership.user_id),
                    # `auth.reauthenticate` targets the session and names the person in its payload.
                    AuditLog.payload["user_id"].as_string() == Membership.user_id,
                ),
            )
        )
        return and_(AuditLog.org_id.is_(None), AuditLog.action.in_(SIGN_IN_ACTIONS), about_a_member)

    @property
    def reads_platform(self) -> bool:
        return self.platform_admin or bool(self.org_ids)


async def audit_access(session: AsyncSession, principal: Principal) -> AuditAccess:
    """What the principal may read; 403 when it is nothing.

    `principal.is_platform_admin()` is NOT used: it is true for every `org_admin` of any organisation."""
    from ..deps import is_instance_admin  # `deps` imports the services

    # The organisations where the principal REALLY may read the audit, not those where they are merely a
    # member: row-level security cannot tell the two apart. Until 2026-09-26 the query had no `where`.
    readable = [org for org in principal.org_roles if principal.can(Permission.AUDIT_READ, org)]
    platform_admin = await is_instance_admin(session, principal)
    if not readable and not platform_admin:
        raise forbidden("reading the audit log is reserved for owners and administrators")
    ids = (await session.execute(select(Organization.id).where(Organization.slug.in_(readable)))).scalars()
    return AuditAccess(org_ids=tuple(ids), platform_admin=platform_admin, reader=principal.user_id)


def names_the_person(user_id: str) -> ColumnElement[bool]:
    """The rows where the person is the actor or the target: one rule for the member's page and the log it
    links to, so that the second holds what the first shows. Both take `attributable_to` with it."""
    target = and_(AuditLog.target_type == "user", AuditLog.target_id == user_id)
    return or_(AuditLog.actor_id == user_id, target)


@dataclass(frozen=True)
class AuditFilters:
    actor: str | None = None
    #: A person's id: the rows where they are the actor or the target.
    person: str | None = None
    target_type: str | None = None
    action: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    q: str | None = None
    #: The window a search was bounded to because no `since` came with it.
    search_since: datetime | None = None

    @classmethod
    def of(
        cls,
        *,
        actor: str | None,
        person: str | None,
        target_type: str | None,
        action: str | None,
        since: datetime | None,
        until: datetime | None,
        q: str | None,
    ) -> AuditFilters:
        search_since = (until or utcnow()) - SEARCH_WINDOW if q and since is None else None
        return cls(actor, person, target_type, action, since or search_since, until, q, search_since)

    def clauses(self, reader: str) -> list[ColumnElement[bool]]:
        """`reader` (`AuditAccess.reader`): a filter by actor or by person passes over the rows whose
        actor they may not learn, or the answer itself would say who it was."""
        found: list[ColumnElement[bool]] = []
        if self.actor:
            # An id, or an e-mail: the column holds the user's id, which nobody types. The RLS of `users`
            # still bounds which people an e-mail can resolve to.
            by_email = select(User.id).where(func.lower(User.email) == self.actor.lower())
            found.append(or_(AuditLog.actor_id == self.actor, AuditLog.actor_id.in_(by_email)))
            found.append(attributable_to(reader))
        if self.person:
            found.append(names_the_person(self.person))
            found.append(attributable_to(reader))
        if self.target_type:
            found.append(AuditLog.target_type == self.target_type)
        if self.action:
            # The action itself or the family under it: `org.connector` is it and `org.connector.*`.
            found.append(
                or_(
                    AuditLog.action == self.action,
                    AuditLog.action.like(f"{like_escape(self.action)}.%", escape="\\"),
                )
            )
        if self.since:
            found.append(AuditLog.ts >= self.since)
        if self.until:
            found.append(AuditLog.ts <= self.until)
        if self.q:
            found.append(_search(self.q, reader))
        return found


def _search(q: str, reader: str) -> ColumnElement[bool]:
    pattern = f"%{like_escape(q)}%"
    people = select(User.id).where(
        or_(User.email.ilike(pattern, escape="\\"), User.display_name.ilike(pattern, escape="\\"))
    )
    return or_(
        # The trace id as the console shows it, its first characters.
        AuditLog.id.like(f"{like_escape(q.lower())}%", escape="\\"),
        AuditLog.action.ilike(pattern, escape="\\"),
        AuditLog.target_id.ilike(pattern, escape="\\"),
        # A person, or words a person chose: not matched on a row that is shown without them (ADR 0359).
        and_(
            attributable_to(reader),
            or_(
                AuditLog.actor_id.in_(people),
                AuditLog.payload["user_id"].as_string().in_(people),
                *[AuditLog.payload[key].as_string().ilike(pattern, escape="\\") for key in SEARCHED_KEYS],
            ),
        ),
    )


def _entries(where: Sequence[ColumnElement[bool]]) -> Any:
    return (
        select(AuditLog, Organization.slug, User.email, User.display_name)
        .outerjoin(Organization, Organization.id == AuditLog.org_id)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(*where)
    )


async def page_of(
    session: AsyncSession, access: AuditAccess, filters: AuditFilters, page: Any
) -> tuple[list[Row], PageMeta]:
    """One keyset page, newest first, of the organisations' entries and the platform's merged: each read is
    cut at the same cursor and limit, so the newest `limit` of both together are the page."""
    clauses = filters.clauses(access.reader)
    rows: list[Any] = []
    more = False
    if access.org_ids:
        rows, meta = await keyset_page(
            session,
            _entries([access.organisation_rows(), *clauses]),
            sort=AuditLog.ts,
            tiebreak=AuditLog.id,
            page=page,
        )
        more = meta.has_more
    if access.reads_platform:
        async with in_platform_scope(session):
            platform, meta = await keyset_page(
                session,
                _entries([access.platform_rows(), *clauses]),
                sort=AuditLog.ts,
                tiebreak=AuditLog.id,
                page=page,
            )
        rows = sorted([*rows, *platform], key=lambda row: (row[0].ts, row[0].id), reverse=True)
        more = more or meta.has_more
    more = more or len(rows) > page.limit
    window = rows[: page.limit]
    cursor = encode_cursor(window[-1][0].ts, window[-1][0].id) if more and window else None
    return window, PageMeta(next_cursor=cursor, has_more=more)


def entry_of(
    row: AuditLog, org: str | None, email: str | None, name: str | None, *, reader: str
) -> AuditEntry:
    """One row of the log, with the organisation's slug (`None`: a platform entry) and the actor's e-mail
    and name when the user is visible in the scope it was read in (the RLS of `users` applies to the join).
    `reader` is the user id of who reads: somebody else's personal gesture comes out without its actor
    (ADR 0359)."""
    entry = AuditEntry(
        id=row.id,
        actor_id=row.actor_id,
        actor_kind=row.actor_kind,
        action=row.action,
        target_type=row.target_type,
        target_id=row.target_id,
        payload=row.payload,
        ts=row.ts,
        org=org,
        actor_email=email,
        actor_name=name or None,
    )
    return masked(entry, reader)


async def entry_detail(session: AsyncSession, principal: Principal, entry_id: str) -> AuditEntryDetail:
    """One entry and its local integrity. 404 for an entry that does not exist OR is outside the scope."""
    access = await audit_access(session, principal)
    one = AuditLog.id == entry_id
    row = (await session.execute(_entries([one, access.organisation_rows()]))).first()
    integrity = None
    if row is not None:
        integrity = await entry_integrity(session, entry_id)
    elif access.reads_platform:
        async with in_platform_scope(session):
            row = (await session.execute(_entries([one, access.platform_rows()]))).first()
            # The place in the platform's chain counts the whole instance's events: the platform's alone.
            if row is not None and access.platform_admin:
                integrity = await entry_integrity(session, entry_id)
    if row is None:
        raise not_found("Audit entry", entry_id)
    entry, org, email, name = row
    return AuditEntryDetail(
        **entry_of(entry, org, email, name, reader=principal.user_id).model_dump(),
        integrity=None
        if integrity is None
        else AuditEntryIntegrity(
            seq=integrity.seq,
            prev_hash=integrity.prev_hash,
            hash=integrity.hash,
            content_matches=integrity.content_matches,
            links_to_previous=integrity.links_to_previous,
        ),
    )
