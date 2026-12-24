# SPDX-License-Identifier: Apache-2.0
"""Reading the audit log: the scope of what a principal may read, and one entry (ADR 0276).

The list (`GET /audit`) and the entry (`GET /audit/{id}`) share ONE rule, `readable_scope`, so that an
entry the list does not show is an entry the page cannot open: a 404, never a 403, so that the existence
of another organisation's trace is not revealed."""

from __future__ import annotations

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit_chain import entry_integrity
from ..db.models import AuditLog, Organization, User
from ..errors import forbidden, not_found
from ..rbac import Principal
from ..schemas import AuditEntry, AuditEntryDetail, AuditEntryIntegrity


async def readable_scope(session: AsyncSession, principal: Principal) -> ColumnElement[bool]:
    """The `where` that bounds `audit_log` to what the principal may read; 403 when it is nothing."""
    from ..rbac import Permission

    # The organisations where the principal REALLY may read the audit — not those where they
    # are merely a member. The RLS already bounds the session to their organisations, but it cannot
    # tell "member of b" from "allowed to read the audit of b": this filter is finer, and it is
    # the one that was missing. Until 2026-09-26 the query had no `where` at all.
    readable = [org for org in principal.org_roles if principal.can(Permission.AUDIT_READ, org)]
    if not readable:
        raise forbidden("reading the audit log is reserved for owners and administrators")

    # Deliberately WITHOUT `is_platform_admin()`: that predicate is true for EVERY `org_admin`
    # of ANY organisation (`rbac.py:112`), so using it here would reopen the leak for the most
    # common role. Platform rows (`org_id IS NULL`: connections, tokens) only come out if the
    # right covers ALL the organisations of the instance — the normal case of a single-organisation
    # installation, and never true for one tenant among others.
    # Under the RLS of `organizations` (0.11), this count is the number of READABLE organisations, and
    # the administrator of every second organisation would pass for covering the instance. No effect:
    # the RLS of `audit_log` only shows `org_id IS NULL` rows in the `*` scope. The filter below
    # is still useful without RLS (SQLite, development).
    total = (await session.execute(select(func.count()).select_from(Organization))).scalar_one()
    whole_instance = len(readable) >= int(total)
    ids = select(Organization.id).where(Organization.slug.in_(readable))
    scope = AuditLog.org_id.in_(ids)
    return or_(scope, AuditLog.org_id.is_(None)) if whole_instance else scope


def names_the_person(user_id: str) -> ColumnElement[bool]:
    """The rows where the person is the actor or the target: one rule for the member's page and the log it
    links to, so that the second holds what the first shows."""
    target = and_(AuditLog.target_type == "user", AuditLog.target_id == user_id)
    return or_(AuditLog.actor_id == user_id, target)


def entry_of(row: AuditLog, org: str | None, email: str | None, name: str | None) -> AuditEntry:
    """One row of the log, with the organisation's slug and the actor's e-mail and name when the user is
    visible in the session's scope (the RLS of `users` applies to the join)."""
    return AuditEntry(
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


async def entry_detail(session: AsyncSession, principal: Principal, entry_id: str) -> AuditEntryDetail:
    """One entry and its local integrity. 404 for an entry that does not exist OR is outside the scope."""
    scope = await readable_scope(session, principal)
    row = (
        await session.execute(
            select(AuditLog, Organization.slug, User.email, User.display_name)
            .outerjoin(Organization, Organization.id == AuditLog.org_id)
            .outerjoin(User, User.id == AuditLog.actor_id)
            .where(AuditLog.id == entry_id, scope)
        )
    ).first()
    if row is None:
        raise not_found("Audit entry", entry_id)
    entry, org, email, name = row
    integrity = await entry_integrity(session, entry.id)
    return AuditEntryDetail(
        **entry_of(entry, org, email, name).model_dump(),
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
