# SPDX-License-Identifier: Apache-2.0
"""The built-in backend: the documents the platform holds, cut, embedded and ranked in its own database.

A wrapper over `index.py` and the existing reading, with no change of behaviour: it ignores the reader, as the
platform's own access rules (`access.py`, `on_behalf.py`) decide which bases a person is served (ADR 0291
decision 6)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from ...db.models import KnowledgeChunk, KnowledgeDocument
from .. import index, okf
from ..embeddings import Embedder
from ..principals import Reader
from ..reading import read as read_text
from ..states import READABLE_STATES
from .base import BUILTIN, BUILTIN_CAPABILITIES, ReadDocument


class BuiltinBackend:
    name = BUILTIN
    capabilities = BUILTIN_CAPABILITIES

    async def search(
        self,
        session: AsyncSession,
        bases: list[Any],
        query: str,
        *,
        k: int,
        reader: Reader,
        embedder: Embedder | None,
        documents: list[str] | None,
    ) -> index.SearchResult:
        return await index.search(session, bases, query, k=k, embedder=embedder, documents=documents)

    async def read(
        self, session: AsyncSession, base: Any, document_id: str, section: str | None, *, reader: Reader
    ) -> ReadDocument | None:
        document = (
            await session.execute(
                select(KnowledgeDocument)
                .options(undefer(KnowledgeDocument.markdown))
                .where(
                    KnowledgeDocument.id == document_id,
                    KnowledgeDocument.knowledge_base_id == base.id,
                    KnowledgeDocument.status.in_(READABLE_STATES),
                )
            )
        ).scalar_one_or_none()
        # A document that declares itself withdrawn is neither indexed nor served (ADR 0174): not read either.
        if document is None or okf.deprecated(document.markdown or ""):
            return None
        # Read as it is laid down for a run: with its OKF header (ADR 0174).
        return ReadDocument(
            knowledge_base=base.slug,
            document_id=document.id,
            document=document.title,
            filename=document.filename,
            version=document.source_version or document.digest,
            reading=read_text(okf.served_document(document), document.filename, section),
        )

    async def stats(self, session: AsyncSession, base: Any) -> dict[str, Any]:
        chunks, documents = (
            await session.execute(
                select(
                    func.count(KnowledgeChunk.id), func.count(func.distinct(KnowledgeChunk.document_id))
                ).where(KnowledgeChunk.knowledge_base_id == base.id)
            )
        ).one()
        return {
            "chunks": int(chunks),
            "documents": int(documents),
            "mode": await index.search_mode(session),
            # Vectors of a former embedding model: ranked by words until a reindex (#2854).
            "to_reindex": await index.to_reindex(session, base.id),
            # The catalogue does not let the embedding model embed: no document can be indexed, and an
            # upload would be `index_failed` (#3370). None when it may.
            "embedding_refusal": await index.embedding_refusal(session, base.org_id),
        }
