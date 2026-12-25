# SPDX-License-Identifier: Apache-2.0
"""A member named with `@` (ADR 0362 §10), under the rule of the member's page (`member_profiles`). Described
with what that page shows everybody who opens it: never their sessions, their work or their administration."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from ...db.models import Membership, User
from ...rbac import Permission
from .. import member_profiles
from .base import Asker, Named, NamedKind, Query
from .matching import contains
from .ranking import beginning_first, best, bounded, listed, rank, title_of, words_of


async def _members(
    who: Asker, *where: Any, order: tuple[Any, ...] = (), limit: int
) -> list[tuple[str, str, str | None]]:
    """(id, e-mail, name) of the people of the organisation whose page the person opens."""
    org = who.organisation.slug
    asked = select(User.id, User.email, User.display_name).where(
        User.id.in_(select(Membership.user_id).where(Membership.org_id == who.organisation.id)),
        User.is_service.is_(False),
        *where,
    )
    if not who.principal.can(Permission.MEMBER_READ, org):
        asked = asked.where(User.id == who.principal.user_id)
    rows = await who.session.execute(asked.order_by(*order, User.updated_at.desc(), User.email).limit(limit))
    return [
        (user_id, email, name)
        for user_id, email, name in rows.all()
        if member_profiles.may_read_member(who.principal, org, user_id)
    ]


def _named(user_id: str, email: str, name: str | None) -> Named:
    return Named("member", user_id, title_of(name or email), email)


class _Members:
    kind = "member"
    inside: frozenset[str] = frozenset()
    reader: str | None = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        words = words_of(query)
        columns = (User.display_name, User.email)
        where = [contains(words, *columns)] if words else []
        order = (beginning_first(words, *columns),) if words else ()
        rows = await _members(who, *where, order=order, limit=query.limit + 1)
        ranked = [(rank(words, name, email) or 0, _named(i, email, name)) for i, email, name in rows]
        return best(ranked, query.limit)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        rows = await _members(who, User.id == ref, limit=1)
        return _named(*rows[0]) if rows else None

    async def describe(self, who: Asker, named: Named) -> str:
        page = await member_profiles.member_profile(
            who.session, who.principal, who.organisation.slug, named.ref
        )
        said = [f"Member: {title_of(page.display_name or page.email)} ({page.email})."]
        if page.job_title:
            said.append(f"Job title: {title_of(page.job_title)}.")
        if page.department:
            said.append(f"Department: {title_of(page.department)}.")
        if page.org_role:
            said.append(f"Role in the organisation: {page.org_role.value}.")
        roles = [f"{r.project_name} ({r.role.value})" for r in page.project_roles]
        said.append(f"Projects: {listed(roles)}.")
        said.append(f"Groups: {listed([group.name for group in page.groups])}.")
        return bounded("\n".join(said))


KIND: NamedKind = _Members()
