# SPDX-License-Identifier: Apache-2.0
"""A knowledge base named with `@` (ADR 0362 §10), read under `knowledge.access.visible_to` with its grants.
A person's own base of discussion files is served, never named (ADR 0237)."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db.models import AgentSessionRecord, KnowledgeBase, KnowledgeDocument, KnowledgeGrant
from ...knowledge import okf
from ...knowledge.access import is_personal, visible_to
from ...knowledge.states import READABLE_STATES
from ..agent_governance import is_member
from ..conversation_web import note_bases_read
from .base import Asker, Named, NamedKind, Query
from .matching import SCAN, contains
from .ranking import beginning_first, best, bounded, rank, title_of, words_of


async def grants_of(session: AsyncSession, ids: list[str]) -> dict[str, list[KnowledgeGrant]]:
    found: dict[str, list[KnowledgeGrant]] = {base_id: [] for base_id in ids}
    rows = await session.execute(select(KnowledgeGrant).where(KnowledgeGrant.knowledge_base_id.in_(ids)))
    for grant in rows.scalars():
        found[grant.knowledge_base_id].append(grant)
    return found


async def readable(who: Asker, *where: object, order: tuple[object, ...] = ()) -> list[KnowledgeBase]:
    """The organisation's bases that meet `where` and that the person reads, in `order`, then the last
    changed first."""
    org = who.organisation.slug
    if not is_member(who.principal, org):
        return []
    rows = await who.session.execute(
        select(KnowledgeBase)
        .where(KnowledgeBase.org_id == who.organisation.id, *where)  # type: ignore[arg-type]
        .order_by(*order, KnowledgeBase.updated_at.desc(), KnowledgeBase.slug)  # type: ignore[arg-type]
        .limit(SCAN)
    )
    bases = [base for base in rows.scalars() if not is_personal(base)]
    grants = await grants_of(who.session, [base.id for base in bases])
    return [base for base in bases if visible_to(who.principal, org, base, grants[base.id])]


def _named(base: KnowledgeBase) -> Named:
    title = title_of(base.name or base.slug)
    return Named("knowledge_base", base.slug, title, base.description, opens=True, row=base)


class _Bases:
    kind = "knowledge_base"
    inside: frozenset[str] = frozenset()
    #: Ask's search tool reads an indexed base it is offered (`conversation_open_object` says so).
    reader: str | None = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        words = words_of(query)
        columns = (KnowledgeBase.name, KnowledgeBase.slug)
        where = [KnowledgeBase.status == "active"]
        if words:
            where.append(contains(words, *columns))
        order = (beginning_first(words, *columns),) if words else ()
        bases = await readable(who, *where, order=order)
        ranked = [(rank(words, b.name, b.slug) or 0, _named(b)) for b in bases]
        return best(ranked, query.limit)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        bases = await readable(who, or_(KnowledgeBase.id == ref, KnowledgeBase.slug == ref))
        return _named(bases[0]) if bases else None

    async def describe(self, who: Asker, named: Named) -> str:
        base: KnowledgeBase = named.row
        said = [f"Knowledge base `{base.slug}`: {title_of(base.name or base.slug)}."]
        if base.description:
            said.append(base.description)
        if base.hidden_from_ask:
            said.append("An administrator hides it from this assistant: its documents are not listed.")
            return bounded("\n".join(said))
        where = (
            KnowledgeDocument.knowledge_base_id == base.id,
            KnowledgeDocument.status.in_(READABLE_STATES),
        )
        count = (await who.session.execute(select(func.count()).where(*where))).scalar_one()
        rows = await who.session.execute(
            select(KnowledgeDocument.id, KnowledgeDocument.title, KnowledgeDocument.markdown)
            .where(*where)
            .order_by(KnowledgeDocument.created_at.desc(), KnowledgeDocument.id)
            .limit(30)
        )
        said.append(f"{count} documents. The latest ones (open one with its id, kind `document`):")
        # A document that declares itself withdrawn is not offered, as in a listing (ADR 0174).
        said += [
            f"- {i}: {title_of(title)}" for i, title, text in rows.all() if not okf.deprecated(text or "")
        ]
        return bounded("\n".join(said))

    async def mark(self, who: Asker, record: AgentSessionRecord, named: Named) -> None:
        """A restricted base's titles are its content (ADR 0114): noted as `knowledge_list` notes them."""
        base: KnowledgeBase = named.row
        if base.restricted and not base.hidden_from_ask:
            note_bases_read(record, [base.slug])


KIND: NamedKind = _Bases()
