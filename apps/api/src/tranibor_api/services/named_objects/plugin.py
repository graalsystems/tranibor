# SPDX-License-Identifier: Apache-2.0
"""An installed plugin named with `@` (ADR 0362 §10), under the rule of the plugin catalogue
(`catalogue_rights.decide`, as `routers.plugins._may_see`). What it is and brought: never the address of its
source."""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select

from ...db.models import OrgPlugin
from ..catalogue_rights import CatalogueAction, decide
from .base import Asker, Named, NamedKind, Query
from .matching import contains
from .ranking import beginning_first, best, bounded, listed, rank, title_of, words_of


async def _plugins(who: Asker, *where: Any, order: tuple[Any, ...] = (), limit: int) -> list[OrgPlugin]:
    if not decide(who.principal, who.organisation.slug, CatalogueAction.SEE).allowed:
        return []
    rows = await who.session.execute(
        select(OrgPlugin)
        .where(OrgPlugin.org_id == who.organisation.id, *where)
        .order_by(*order, OrgPlugin.installed_at.desc(), OrgPlugin.name)
        .limit(limit)
    )
    return list(rows.scalars())


def _named(row: OrgPlugin) -> Named:
    return Named("plugin", row.name, title_of(row.name), row.version, row=row)


class _Plugins:
    kind = "plugin"
    inside: frozenset[str] = frozenset()
    reader: str | None = None

    async def offered(self, who: Asker) -> bool:
        return decide(who.principal, who.organisation.slug, CatalogueAction.SEE).allowed

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        words = words_of(query)
        where = [contains(words, OrgPlugin.name)] if words else []
        order = (beginning_first(words, OrgPlugin.name),) if words else ()
        rows = await _plugins(who, *where, order=order, limit=query.limit + 1)
        ranked = [(rank(words, r.name) or 0, _named(r)) for r in rows]
        return best(ranked, query.limit)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        asked = or_(OrgPlugin.id == ref, OrgPlugin.name == ref)
        rows = sorted(await _plugins(who, asked, limit=2), key=lambda row: row.name != ref)
        return _named(rows[0]) if rows else None

    async def describe(self, who: Asker, named: Named) -> str:
        row: OrgPlugin = named.row
        metadata = (row.manifest or {}).get("metadata") or {}
        said = [f"Plugin `{row.name}`, version {row.version} ({row.status})."]
        said += [str(metadata[key]) for key in ("description",) if metadata.get(key)]
        if metadata.get("publisher"):
            said.append(f"Publisher: {title_of(metadata['publisher'])}.")
        for what, names in (row.contents or {}).items():
            if names:
                said.append(f"{what}: {listed([str(name) for name in names])}.")
        return bounded("\n".join(said))


KIND: NamedKind = _Plugins()
