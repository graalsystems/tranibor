# SPDX-License-Identifier: Apache-2.0
"""One door to a knowledge base's index, whichever backend holds it (ADR 0291).

Every call site (the console's search, a run's `knowledge_search` and `knowledge_read`, a conversation's
tools, the stats on a base's page) goes through here. A search over bases of both backends asks each, and
fuses their rankings by reciprocal rank (`index.fuse`): the scores of two indexes are not comparable, but
their ranks are.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ...errors import ApiError, conflict
from .. import index
from ..embeddings import Embedder
from ..principals import Reader
from .base import (
    BUILTIN,
    EXTERNAL,
    EXTERNAL_MODE,
    REASONS,
    IndexMisconfiguredError,
    KnowledgeIndexBackend,
    ReadDocument,
    is_external,
)
from .builtin import BuiltinBackend
from .connectors import close_adapters
from .external import ExternalBackend

_BACKENDS: dict[str, KnowledgeIndexBackend] = {BUILTIN: BuiltinBackend(), EXTERNAL: ExternalBackend()}


def backend_of(base: Any) -> KnowledgeIndexBackend:
    return _BACKENDS[EXTERNAL if is_external(base) else BUILTIN]


def require(base: Any, capability: str) -> None:
    """Refuses (409) what the base's backend cannot do, naming the reason; a built-in base passes."""
    if getattr(backend_of(base).capabilities, capability):
        return
    raise conflict(
        f"knowledge base `{base.slug}` is an external index: it cannot {_VERBS[capability]}: "
        f"{REASONS[capability]}"
    )


_VERBS = {
    "uploads": "take uploaded documents",
    "sources": "sync documents from sources",
    "reindex": "be reindexed",
    "evaluate": "run an eval set",
    "distill": "be distilled",
}


def _key(hit: index.Hit) -> str:
    return f"{hit.knowledge_base}\x00{hit.document_id}\x00{' > '.join(hit.heading_path)}"


async def search(
    session: AsyncSession,
    bases: list[Any],
    query: str,
    *,
    k: int = 5,
    reader: Reader | None = None,
    embedder: Embedder | None = None,
    documents: list[str] | None = None,
    strict: bool = False,
) -> index.SearchResult:
    """The `k` best passages of these bases for `query`, each with what a citation needs.

    `reader` is whom the search is for (nobody when absent: an external index then answers only documents
    with no restriction). `strict`: a misconfigured external base raises `IndexMisconfiguredError` (the
    console, which tells an administrator); otherwise it is left out and named in `unavailable` (an agent is
    told the index did not answer, never why).

    The mode is the built-in index's when it has passages, or when no external base answered with any (it
    ranks as it always did); `external` when only external bases did. When both do, the built-in mode is
    kept: it is the deployment's own, and what comes from an index is told by each passage's `source_url`
    and its base.
    """
    reader = reader or Reader.nobody()
    external = [b for b in bases if is_external(b)]
    builtin = [b for b in bases if not is_external(b)]
    built = _BACKENDS[BUILTIN]
    if not external:
        return await built.search(
            session, builtin, query, k=k, reader=reader, embedder=embedder, documents=documents
        )
    outside = await _BACKENDS[EXTERNAL].search(
        session, external, query, k=k, reader=reader, embedder=embedder, documents=documents
    )
    if strict and outside.misconfigured:
        slug, message = next(iter(outside.misconfigured.items()))
        raise IndexMisconfiguredError(slug, message)
    if not builtin:
        return outside
    inside = await built.search(
        session, builtin, query, k=k, reader=reader, embedder=embedder, documents=documents
    )
    merged = index.SearchResult(
        mode=inside.mode if inside.hits or not outside.hits else EXTERNAL_MODE,
        lexical_only=inside.lexical_only,
        reranked=inside.reranked,
        unavailable=outside.unavailable,
        misconfigured=outside.misconfigured,
    )
    if not outside.hits:
        merged.hits = inside.hits
    elif not inside.hits:
        merged.hits = outside.hits
        merged.mode = EXTERNAL_MODE
    else:
        by_key = {_key(h): h for h in [*inside.hits, *outside.hits]}
        fused = index.fuse([_key(h) for h in inside.hits], [_key(h) for h in outside.hits])
        merged.hits = [
            replace(by_key[key], score=round(score, 6)) for key, score in fused[: max(1, min(k, 20))]
        ]
    return merged


async def read(
    session: AsyncSession, base: Any, document_id: str, section: str | None, *, reader: Reader | None = None
) -> ReadDocument | None:
    """One document of the base, whole or one section; `None` when absent or not visible to the reader."""
    return await backend_of(base).read(session, base, document_id, section, reader=reader or Reader.nobody())


async def stats(session: AsyncSession, base: Any) -> dict[str, Any]:
    return await backend_of(base).stats(session, base)


def unavailable_error(error: Exception) -> ApiError:
    """What a run's sidecar is told when an external index cannot be read: it is not answering, never why."""
    from ...errors import upstream

    return upstream("knowledge index", "the knowledge index of this base is not answering; try again later")


__all__ = [
    "backend_of",
    "close_adapters",
    "is_external",
    "read",
    "require",
    "search",
    "stats",
    "unavailable_error",
]
