# SPDX-License-Identifier: Apache-2.0
"""A group of the organisation named with `@` (ADR 0362 §10), under `org_groups.require_read`. Its members by
name, without their e-mail addresses."""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select

from ...db.models import OrgGroup
from ...errors import ApiError
from .. import org_groups
from .base import Asker, Named, NamedKind, Query
from .matching import contains
from .ranking import beginning_first, best, bounded, listed, rank, title_of, words_of


def _readable(who: Asker) -> bool:
    try:
        org_groups.require_read(who.principal, who.organisation.slug)
    except ApiError:
        return False
    return True


async def _groups(who: Asker, *where: Any, order: tuple[Any, ...] = (), limit: int) -> list[OrgGroup]:
    if not _readable(who):
        return []
    rows = await who.session.execute(
        select(OrgGroup)
        .where(OrgGroup.org_id == who.organisation.id, *where)
        .order_by(*order, OrgGroup.updated_at.desc(), OrgGroup.slug)
        .limit(limit)
    )
    return list(rows.scalars())


def _named(row: OrgGroup) -> Named:
    return Named("group", row.slug, title_of(row.name or row.slug), row.description, row=row)


class _Groups:
    kind = "group"
    inside: frozenset[str] = frozenset()
    reader: str | None = None

    async def offered(self, who: Asker) -> bool:
        return _readable(who)

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        words = words_of(query)
        columns = (OrgGroup.name, OrgGroup.slug)
        where = [contains(words, *columns)] if words else []
        order = (beginning_first(words, *columns),) if words else ()
        rows = await _groups(who, *where, order=order, limit=query.limit + 1)
        ranked = [(rank(words, r.name, r.slug) or 0, _named(r)) for r in rows]
        return best(ranked, query.limit)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        asked = or_(OrgGroup.id == ref, OrgGroup.slug == ref)
        rows = sorted(await _groups(who, asked, limit=2), key=lambda row: row.slug != ref)
        return _named(rows[0]) if rows else None

    async def describe(self, who: Asker, named: Named) -> str:
        group: OrgGroup = named.row
        members = await org_groups.list_members(who.session, group)
        said = [f"Group `{group.slug}`: {named.title} (source: {group.source})."]
        if group.description:
            said.append(group.description)
        names = [member.display_name or "a member without a name" for member in members]
        said.append(f"{len(members)} members: {listed(names)}.")
        return bounded("\n".join(said))


KIND: NamedKind = _Groups()
