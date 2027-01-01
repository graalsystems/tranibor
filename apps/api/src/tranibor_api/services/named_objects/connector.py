# SPDX-License-Identifier: Apache-2.0
"""A connector of the organisation named with `@` (ADR 0362 §10), under the rule of `listOrgConnectors`. Its
name, type, state and operations by name: never its configuration, its address, its credentials or the last
error its server answered."""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select

from ...db.models import ConnectorOperation, OrgConnector
from ..catalogue_rights import hidden_from
from ..connector_view import title_of as connector_title
from ..org_connector_access import may_read
from .base import Asker, Named, NamedKind, Query
from .matching import contains
from .ranking import beginning_first, best, bounded, listed, rank, title_of, words_of


async def _connectors(who: Asker, *where: Any, order: tuple[Any, ...] = (), limit: int) -> list[OrgConnector]:
    if not may_read(who.principal, who.organisation.slug):
        return []
    hidden = await hidden_from(who.session, who.principal, who.organisation.id, who.organisation.slug)
    rows = await who.session.execute(
        select(OrgConnector)
        .where(OrgConnector.org_id == who.organisation.id, OrgConnector.id.not_in(hidden), *where)
        .order_by(*order, OrgConnector.updated_at.desc(), OrgConnector.name)
        .limit(limit)
    )
    return list(rows.scalars())


def _named(row: OrgConnector) -> Named:
    title = title_of(connector_title(row)[0])
    return Named("connector", row.name, title, f"{row.kind} · {row.type}", row=row)


class _Connectors:
    kind = "connector"
    inside: frozenset[str] = frozenset()
    reader: str | None = None

    async def offered(self, who: Asker) -> bool:
        return may_read(who.principal, who.organisation.slug)

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        words = words_of(query)
        columns = (OrgConnector.name, OrgConnector.title)
        where = [contains(words, *columns)] if words else []
        order = (beginning_first(words, *columns),) if words else ()
        rows = await _connectors(who, *where, order=order, limit=query.limit + 1)
        ranked = [(rank(words, r.name, r.title) or 0, _named(r)) for r in rows]
        return best(ranked, query.limit)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        asked = or_(OrgConnector.id == ref, OrgConnector.name == ref)
        rows = sorted(await _connectors(who, asked, limit=2), key=lambda row: row.name != ref)
        return _named(rows[0]) if rows else None

    async def describe(self, who: Asker, named: Named) -> str:
        row: OrgConnector = named.row
        operations = (
            await who.session.execute(
                select(ConnectorOperation.name)
                .where(ConnectorOperation.connector_id == row.id)
                .order_by(ConnectorOperation.name)
            )
        ).scalars()
        said = [
            f"Connector `{row.name}`: {named.title}. Capability {row.kind}, type {row.type}, state "
            f"{row.status}.",
            f"Operations: {listed(list(operations))}.",
        ]
        return bounded("\n".join(said))


KIND: NamedKind = _Connectors()
