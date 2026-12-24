# SPDX-License-Identifier: Apache-2.0
"""A document of a knowledge base named with `@` (ADR 0362 §10): of a base the person reads
(`named_objects.knowledge_base.readable`), found inside one or by words, never a person's discussion file nor
a document of a base hidden from Ask. An external index's documents are not rows here, and are not named."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import undefer

from ...db.models import AgentSessionRecord, KnowledgeBase, KnowledgeDocument
from ...knowledge import okf
from ...knowledge.states import READABLE_STATES
from ..conversation_signals import note_citations
from ..conversation_web import taint
from . import knowledge_base
from .base import Asker, Named, NamedKind, Query
from .matching import contains
from .ranking import beginning_first, best, bounded, rank, title_of, words_of


def _named(document: KnowledgeDocument, base: KnowledgeBase) -> Named:
    return Named(
        "document",
        document.id,
        title_of(document.title or document.filename),
        title_of(base.name or base.slug),
        # A restricted base's title is its content: naming it marks the discussion (ADR 0114).
        marks=(base.slug,) if base.restricted else (),
        row=(document.id, base),
    )


async def _bases(who: Asker, *where: object) -> dict[str, KnowledgeBase]:
    found = await knowledge_base.readable(who, KnowledgeBase.hidden_from_ask.is_(False), *where)
    return {base.id: base for base in found}


class _Documents:
    kind = "document"
    inside: frozenset[str] = frozenset({"knowledge_base"})
    reader: str | None = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        words = words_of(query)
        within = query.within
        if within is None and not words:
            return [], False
        if within is not None and within.kind != "knowledge_base":
            return [], False
        bases = await _bases(who, *([KnowledgeBase.slug == within.ref] if within is not None else []))
        if not bases:
            return [], False
        columns = (KnowledgeDocument.title, KnowledgeDocument.filename)
        asked = select(KnowledgeDocument).where(
            KnowledgeDocument.knowledge_base_id.in_(list(bases)),
            KnowledgeDocument.status.in_(READABLE_STATES),
        )
        if words:
            asked = asked.where(contains(words, *columns)).order_by(beginning_first(words, *columns))
        rows = await who.session.execute(
            asked.order_by(KnowledgeDocument.updated_at.desc(), KnowledgeDocument.id).limit(query.limit + 1)
        )
        ranked = [
            (rank(words, d.title, d.filename) or 0, _named(d, bases[d.knowledge_base_id]))
            for d in rows.scalars()
        ]
        return best(ranked, query.limit)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        document = await who.session.get(KnowledgeDocument, ref)
        if document is None or document.status not in READABLE_STATES:
            return None
        base = (await _bases(who, KnowledgeBase.id == document.knowledge_base_id)).get(
            document.knowledge_base_id
        )
        return _named(document, base) if base is not None else None

    async def _text(self, who: Asker, document_id: str) -> KnowledgeDocument:
        rows = await who.session.execute(
            select(KnowledgeDocument)
            .options(undefer(KnowledgeDocument.markdown))
            .where(KnowledgeDocument.id == document_id)
        )
        return rows.scalar_one()

    async def describe(self, who: Asker, named: Named) -> str:
        document_id, base = named.row
        document = await self._text(who, document_id)
        head = f"Document `{title_of(document.filename)}` of the knowledge base `{base.slug}`."
        if okf.deprecated(document.markdown or ""):
            return f"{head}\nIt declares itself withdrawn: its text is not offered."
        return bounded(f"{head}\n\n{okf.served_document(document)}")

    async def mark(self, who: Asker, record: AgentSessionRecord, named: Named) -> None:
        """Cited as a passage read is, and a restricted base taints as `taint_from_reads` does."""
        document_id, base = named.row
        document = await self._text(who, document_id)
        version = document.source_version or document.digest
        cited = {"document_id": document.id, "title": document.title, "version": version, "base": base.slug}
        await note_citations(who.session, record, [cited])
        if base.restricted:
            taint(record, "restricted_passage", [base.slug])


KIND: NamedKind = _Documents()
