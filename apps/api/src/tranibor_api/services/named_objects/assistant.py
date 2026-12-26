# SPDX-License-Identifier: Apache-2.0
"""An assistant named with `@` (ADR 0362 §10): an installation of the person's audience
(`assistant_access.holds`), as `listMyAssistants` gives them. Never its configuration or its groups."""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select

from ...db.models import AssistantInstallation
from ...rbac import Permission
from ..assistant_access import holds
from ..assistants import manifest
from .base import Asker, Named, NamedKind, Query
from .matching import SCAN, contains
from .ranking import beginning_first, best, bounded, rank, title_of, words_of


async def _installations(who: Asker, *where: Any, order: tuple[Any, ...] = ()) -> list[AssistantInstallation]:
    rows = await who.session.execute(
        select(AssistantInstallation)
        .where(AssistantInstallation.org_id == who.organisation.id, *where)
        .order_by(*order, AssistantInstallation.updated_at.desc(), AssistantInstallation.slug)
        .limit(SCAN)
    )
    org = who.organisation.slug
    return [row for row in rows.scalars() if holds(who.principal, Permission.ASSISTANT_USE, org, row)]


def _named(row: AssistantInstallation) -> Named:
    return Named("assistant", row.slug, title_of(row.assistant_name), row.slug, row=row)


class _Assistants:
    kind = "assistant"
    inside: frozenset[str] = frozenset()
    reader: str | None = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        words = words_of(query)
        columns = (AssistantInstallation.assistant_name, AssistantInstallation.slug)
        where = [contains(words, *columns)] if words else []
        order = (beginning_first(words, *columns),) if words else ()
        rows = await _installations(who, *where, order=order)
        ranked = [(rank(words, r.assistant_name, r.slug) or 0, _named(r)) for r in rows]
        return best(ranked, query.limit)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        asked = or_(AssistantInstallation.id == ref, AssistantInstallation.slug == ref)
        rows = sorted(await _installations(who, asked), key=lambda row: row.slug != ref)
        return _named(rows[0]) if rows else None

    async def describe(self, who: Asker, named: Named) -> str:
        row: AssistantInstallation = named.row
        metadata = ((await manifest(who.session, row)) or {}).get("metadata") or {}
        said = [
            f"Assistant `{row.slug}`: {title_of(metadata.get('display_name') or row.assistant_name)} "
            f"({row.status})."
        ]
        if metadata.get("description"):
            said.append(str(metadata["description"]))
        return bounded("\n".join(said))


KIND: NamedKind = _Assistants()
