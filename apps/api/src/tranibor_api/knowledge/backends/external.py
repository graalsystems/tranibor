# SPDX-License-Identifier: Apache-2.0
"""The external backend: a base that is a window on an index the organisation runs (ADR 0291).

The platform holds no document, chunk or source of such a base. A search asks the index through the base's
`knowledge-index` connector, with the index's project, the base's source and container filters, and the
principals of the person it reads for (`principals.py`); the index decides which documents that person sees,
and answers a document they may not see exactly as one that does not exist.

An index that cannot answer (unreachable, too slow, its circuit open) degrades the search: the base is named
in `SearchResult.unavailable` and the other bases still answer. One that refuses the credential or the role is
a configuration error (`IndexMisconfiguredError`), for the administrators.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.knowledge_index import (
    IndexFilters,
    IndexHit,
    IndexRefusedError,
    IndexUnavailableError,
    KnowledgeIndexAdapter,
)

from ...logging import get_logger
from .. import index
from ..embeddings import Embedder
from ..principals import Reader
from ..reading import read as read_text
from .base import (
    EXTERNAL,
    EXTERNAL_CAPABILITIES,
    EXTERNAL_MODE,
    IndexMisconfiguredError,
    IndexUnavailableForReadError,
    ReadDocument,
)
from .connectors import adapter_of

logger = get_logger("tranibor.knowledge.backends.external")

#: The separator of a section's heading trail in the index (`A > B`).
TRAIL = " > "


def project_of(base: Any) -> str:
    project = (base.index_config or {}).get("project")
    if not isinstance(project, str) or not project:
        raise IndexMisconfiguredError(
            base.slug, f"the knowledge base `{base.slug}` names no `index_config.project`"
        )
    return project


def filters_of(base: Any) -> IndexFilters:
    config = base.index_config or {}
    return IndexFilters(
        sources=tuple(str(s) for s in config.get("sources") or ()),
        containers=tuple(str(c) for c in config.get("containers") or ()),
    )


def last_segment(path: str) -> str:
    return path.rstrip("/").rsplit("/", 1)[-1] or path


def _hit(slug: str, hit: IndexHit) -> index.Hit:
    title = (hit.title or "").strip() or last_segment(hit.path)
    return index.Hit(
        knowledge_base=slug,
        document_id=hit.path,
        document=title,
        filename=title,
        heading_path=[part for part in hit.section.split(TRAIL) if part] if hit.section else [],
        excerpt=hit.excerpt[: index.EXCERPT],
        score=round(float(hit.score), 6),
        source_url=hit.url,
    )


def _refused(base: Any, error: IndexRefusedError) -> IndexMisconfiguredError:
    return IndexMisconfiguredError(
        base.slug,
        f"the index of the knowledge base `{base.slug}` refused the connector "
        f"`{base.index_connector}`: {error}",
    )


class ExternalBackend:
    name = EXTERNAL
    capabilities = EXTERNAL_CAPABILITIES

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
        """The `k` best passages of these external bases, fused when there are several.

        A base that cannot answer is named in `unavailable` and the others still answer; one that is
        misconfigured is also in `misconfigured`, which the router raises for an administrator and keeps from
        an agent."""
        result = index.SearchResult(mode=EXTERNAL_MODE)
        if not query.strip() or documents is not None:
            # A search limited to documents (a discussion's files) is the built-in index's.
            return result
        asked: list[tuple[Any, KnowledgeIndexAdapter, tuple[str, ...]]] = []
        for base in bases:
            try:
                asked.append((base, await adapter_of(session, base), await reader.principals(session, base)))
            except IndexMisconfiguredError as error:
                self._misconfigured(result, base, error)
        width = max(1, min(k, 20))

        async def one(base: Any, adapter: KnowledgeIndexAdapter, principals: tuple[str, ...]) -> Any:
            return await adapter.search(
                project=project_of(base),
                query=query,
                k=width,
                principals=principals,
                filters=filters_of(base),
            )

        answers = await asyncio.gather(*(one(*each) for each in asked), return_exceptions=True)
        rankings: list[list[str]] = []
        by_key: dict[str, index.Hit] = {}
        for (base, _, _), answer in zip(asked, answers, strict=True):
            if isinstance(answer, IndexRefusedError):
                self._misconfigured(result, base, _refused(base, answer))
            elif isinstance(answer, IndexMisconfiguredError):
                self._misconfigured(result, base, answer)
            elif isinstance(answer, IndexUnavailableError):
                logger.warning("knowledge.index.unavailable", base=base.slug, error=str(answer)[:300])
                result.unavailable.append(base.slug)
            elif isinstance(answer, BaseException):
                raise answer
            else:
                ranking = []
                for raw in answer.hits:
                    hit = _hit(base.slug, raw)
                    key = f"{hit.knowledge_base}\x00{hit.document_id}\x00{TRAIL.join(hit.heading_path)}"
                    if key not in by_key:
                        by_key[key] = hit
                        ranking.append(key)
                rankings.append(ranking)
        if len(rankings) == 1:
            # One index: its own scores and order stand.
            result.hits = [by_key[key] for key in rankings[0]][:width]
        else:
            result.hits = [
                replace(by_key[key], score=round(score, 6)) for key, score in index.fuse(*rankings)[:width]
            ]
        return result

    @staticmethod
    def _misconfigured(result: index.SearchResult, base: Any, error: IndexMisconfiguredError) -> None:
        logger.error("knowledge.index.misconfigured", base=base.slug, connector=base.index_connector)
        result.unavailable.append(base.slug)
        result.misconfigured[base.slug] = error.message

    async def read(
        self, session: AsyncSession, base: Any, document_id: str, section: str | None, *, reader: Reader
    ) -> ReadDocument | None:
        """The document at this index path, whole; the section is cut here, so that its number in the outline
        (`2.3`) and its heading path read the same as for a built-in document. `None`: absent or not visible
        to the reader: the index does not tell which."""
        adapter = await adapter_of(session, base)
        principals = await reader.principals(session, base)
        try:
            found = await adapter.read(
                project=project_of(base),
                path=document_id,
                section=None,
                principals=principals,
                filters=filters_of(base),  # the base's scope holds for a read by path too
            )
        except IndexUnavailableError as error:
            logger.warning("knowledge.index.unavailable", base=base.slug, error=str(error)[:300])
            raise IndexUnavailableForReadError(base.slug) from error
        except IndexRefusedError as error:
            logger.error("knowledge.index.refused", base=base.slug, connector=base.index_connector)
            raise _refused(base, error) from error
        if found is None:
            return None
        title = (found.title or "").strip() or last_segment(found.path)
        return ReadDocument(
            knowledge_base=base.slug,
            document_id=found.path,
            document=title,
            filename=title,
            version="",
            reading=read_text(found.markdown, title, section),
            source_url=found.url,
        )

    async def stats(self, session: AsyncSession, base: Any) -> dict[str, Any]:
        """What the index says it holds for this base's project; the console's `index` block. A refused or
        missing connector is told here, to the administrators who read this page."""
        try:
            adapter = await adapter_of(session, base)
            stats = await adapter.stats(project=project_of(base))
        except IndexMisconfiguredError as error:
            return {"chunks": 0, "documents": 0, "mode": EXTERNAL_MODE, "error": error.message}
        except IndexRefusedError as error:
            return {
                "chunks": 0,
                "documents": 0,
                "mode": EXTERNAL_MODE,
                "error": _refused(base, error).message,
            }
        except IndexUnavailableError:
            return {
                "chunks": 0,
                "documents": 0,
                "mode": EXTERNAL_MODE,
                "error": f"the index of the knowledge base `{base.slug}` is not answering",
            }
        return {
            "chunks": stats.sections,
            "documents": stats.documents,
            "mode": EXTERNAL_MODE,
            "restricted_documents": stats.restricted,
            "last_ingest_at": stats.last_ingest_at.isoformat() if stats.last_ingest_at else None,
        }
