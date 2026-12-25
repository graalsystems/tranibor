# SPDX-License-Identifier: Apache-2.0
"""The knowledge index: contextual chunks, and a hybrid search that cites (S33-03, ADR 0051).

Three ways to rank, chosen by what the database offers — and the answer always says which (`mode`):

- `hybrid`: PostgreSQL full-text rank (`ts_rank_cd` over `search_tsv`) and pgvector cosine distance
  (`embedding_vec <=>`), fused by reciprocal rank;
- `full-text`: PostgreSQL without pgvector, or no embedder (no gateway key): the full-text rank alone;
- `in-process`: SQLite (development, tests): a BM25 rank and cosine over the JSON embeddings, fused
  the same way, computed in the process.

A search only ever reads the knowledge bases it is given; who may search which base is decided by
the caller (`access.py`): the console by the human's scope, the internal API by the run's project.
"""

from __future__ import annotations

import asyncio
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import partial
from typing import Any

import httpx
from sqlalchemy import bindparam, delete, func, literal_column, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer
from tranibor_core import utcnow

from ..config import get_settings
from ..db.models import KnowledgeBase, KnowledgeChunk, KnowledgeDocument
from ..db.session import session_scope
from ..logging import get_logger
from . import offload, okf, rerank
from .chunking import chunk
from .embeddings import (
    Embedder,
    ModelNotAllowedError,
    check_model_usage,
    cosine,
    embedding_model,
    get_embedder,
    words,
)
from .language import DEFAULT as DEFAULT_LANGUAGE
from .language import config_of, folded_sql, query_terms
from .language import tokens as tokenize
from .rerank import get_reranker
from .states import READABLE_STATES
from .terms import content_words

logger = get_logger("choregos.knowledge.index")

HYBRID, FULL_TEXT, IN_PROCESS = "hybrid", "full-text", "in-process"
#: How many candidates each ranking proposes before the fusion.
CANDIDATES = 50
#: Reciprocal rank fusion constant (Cormack et al., 2009).
RRF_K = 60
EXCERPT = 600
#: The longest a search waits for its query's embedding, in seconds, retries included. A search is
#: part of a person's turn: past this it ranks by words alone (S63-112).
QUERY_DEADLINE = 8.0
#: `search_tsv_lang` of a base of a language (`fill_language`): its text as written and folded.
LANGUAGE_TSV = (
    "to_tsvector(CAST(:config AS regconfig), text) "
    f"|| to_tsvector(CAST(:config AS regconfig), {folded_sql('text')})"
)


@dataclass
class Hit:
    knowledge_base: str
    document_id: str
    document: str
    filename: str
    heading_path: list[str]
    excerpt: str
    score: float
    #: an `external` base's document, where it lives at its source (a citation links to it); None for a
    #: document the platform holds
    source_url: str | None = None
    #: the lifecycle its document's OKF header declares (ADR 0174): `draft` or `stable` (a `deprecated`
    #: document is not indexed); `stale` when now is past its `stale_after`. An agent that reads only
    #: hits must know it is citing a draft, or a page its owner said would be out of date by now.
    status: str = "stable"
    stale: bool = False
    #: the open conflicts whose sentence this passage holds (S88-13): the other side's file, section and
    #: subject. Served only where the deployment turned it on (`knowledge_disputed_hits`, ADR 0346 §12).
    disputed: list[dict[str, str]] = field(default_factory=list)
    #: a passage of a page OCR read: `{"page", "model", "version"}` (ADR 0354 §4). A citation of it says the
    #: text was read by OCR, by which model, and not taken from the file.
    read_by: dict[str, Any] | None = None


@dataclass
class SearchResult:
    mode: str
    hits: list[Hit] = field(default_factory=list)
    #: The gateway could not embed the query, so the hits are ranked by their words alone: a caller
    #: that tells a person (or a model) what it found must say so (S63-112).
    lexical_only: bool = False
    #: A reranking model ordered the hits (ADR 0381); off, refused or down, the order is the fusion's.
    reranked: bool = False
    #: The `external` bases whose index did not answer (unreachable, too slow, circuit open, misconfigured):
    #: their passages are missing, which a caller that tells a person what it found must say (ADR 0291).
    unavailable: list[str] = field(default_factory=list)
    #: Among them, those that cannot be used as configured (no connector, a refused credential), by slug: the
    #: sentence an administrator reads. Never shown to an agent as content.
    misconfigured: dict[str, str] = field(default_factory=dict)


async def has_vector_column(session: AsyncSession) -> bool:
    """Whether the migration could give the chunks a pgvector column (never on SQLite)."""
    if get_settings().is_sqlite:
        return False
    found = await session.execute(
        text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name = 'knowledge_chunks' AND column_name = 'embedding_vec'"
        )
    )
    return found.scalar() is not None


async def search_mode(session: AsyncSession, embedder: Embedder | None = None) -> str:
    if get_settings().is_sqlite:
        return IN_PROCESS
    embedder = embedder if embedder is not None else get_embedder()
    return HYBRID if embedder is not None and await has_vector_column(session) else FULL_TEXT


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{v:.7g}" for v in vector) + "]"


# ───────────────────────────── indexing ─────────────────────────────


async def index_document(org: str, document_id: str, embedder: Embedder | None = None) -> int:
    """(Re)builds the chunks of one ready document of an `index` base; returns how many.

    A document the index refuses is not left `ready` (#3370): it becomes `index_failed`, with the reason, in
    its own transaction (the failed one is rolled back), and the failure is raised again for the caller."""
    try:
        async with session_scope(orgs=[org]) as session:
            return await index_in_session(session, document_id, embedder)
    except Exception as failure:
        await mark_index_failed(org, document_id, failure)
        raise


def failure_reason(failure: BaseException) -> str:
    """One sentence for a person: what the index refused, kept on the document."""
    return (str(failure) or type(failure).__name__)[:500]


async def mark_index_failed(org: str, document_id: str, failure: BaseException) -> None:
    """Records that a converted document could not be indexed: `index_failed`, with the reason. A document
    that is not `ready` (or already `index_failed`) is left as it is."""
    async with session_scope(orgs=[org]) as session:
        await session.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == document_id, KnowledgeDocument.status.in_(READABLE_STATES))
            .values(status="index_failed", error=failure_reason(failure), updated_at=utcnow())
        )


async def embedding_refusal(session: AsyncSession, org_id: str) -> str | None:
    """The sentence of the catalogue when the embedding model may not embed for this organisation, else
    None. Nothing is refused where no embedding is computed (no embedder: the index is full-text only)."""
    if get_embedder() is None or await search_mode(session) == FULL_TEXT:
        return None
    try:
        await check_model_usage(session, org_id, embedding_model(get_settings()), "embed")
    except ModelNotAllowedError as refusal:
        return str(refusal)
    return None


def is_indexed(base: Any) -> bool:
    """Whether a base has chunks: an `index` base always, a `files` base its curator chose to index (S88-07).

    Indexing is not serving: `search` reads only `index` bases unless told otherwise (the eval, the audit).
    A base on an external index (ADR 0291) holds no chunk here: its index is the external one."""
    if getattr(base, "index_backend", "builtin") == "external":
        return False
    return base.serving_mode == "index" or bool(getattr(base, "indexed", False))


async def index_in_session(session: AsyncSession, document_id: str, embedder: Embedder | None = None) -> int:
    """`index_document` inside the caller's session, which keeps its scope: a PERSONAL base (ADR 0237) is
    visible to its owner's session only, so its documents are indexed from the request that owns them."""
    document = (
        await session.execute(
            select(KnowledgeDocument)
            .options(undefer(KnowledgeDocument.markdown))
            .where(KnowledgeDocument.id == document_id)
        )
    ).scalar_one_or_none()
    if document is None:
        return 0
    base = await session.get(KnowledgeBase, document.knowledge_base_id)
    await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id))
    if base is None or not is_indexed(base) or document.status not in READABLE_STATES:
        return 0
    markdown = document.markdown or ""
    # A document that declares itself withdrawn is not searched; its OKF header is not text to
    # search, and a `verified` claim in it must not reach an agent as a passage (ADR 0174).
    if okf.deprecated(markdown):
        return 0
    _, body = okf.split(markdown)
    # Cutting a long document is CPU-bound: a worker process, not the API's event loop (S39-26). Each
    # chunk's prefix names the document's file as well as its title (S88-17).
    chunks = await offload.run(partial(chunk, filename=document.filename), body, document.title)
    if not chunks:
        return 0
    embedder = embedder if embedder is not None else get_embedder()
    vectors: list[list[float]] | None = None
    mode = await search_mode(session, embedder)
    if embedder is not None and mode != FULL_TEXT:
        # The organisation's catalogue decides whether this model may embed (ADR 0060).
        await check_model_usage(session, document.org_id, embedding_model(get_settings()), "embed")
        vectors = await embedder.embed([c.text for c in chunks])
    rows = [
        KnowledgeChunk(
            org_id=document.org_id,
            knowledge_base_id=base.id,
            document_id=document.id,
            ordinal=c.ordinal,
            heading_path=c.heading_path,
            body=c.body,
            text=c.text,
            read_by=c.read_by,
            embedding=vectors[i] if vectors is not None and mode == IN_PROCESS else None,
            embedding_model=getattr(embedder, "model", None) if vectors is not None else None,
        )
        for i, c in enumerate(chunks)
    ]
    session.add_all(rows)
    await session.flush()
    if not get_settings().is_sqlite and base.language != DEFAULT_LANGUAGE:
        await fill_language(session, base, document_id=document_id)
    if vectors is not None and mode == HYBRID:
        await session.execute(
            text("UPDATE knowledge_chunks SET embedding_vec = CAST(:v AS vector) WHERE id = :id"),
            [{"id": row.id, "v": _vector_literal(vectors[i])} for i, row in enumerate(rows)],
        )
    if document.status == "index_failed":
        # A reindex (the model was allowed, the gateway is back) brings it back (#3370).
        document.status, document.error = "ready", None
    logger.info("knowledge.document.indexed", document=document_id, chunks=len(rows), mode=mode)
    return len(rows)


async def fill_language(
    session: AsyncSession, base: KnowledgeBase, *, document_id: str | None = None
) -> None:
    """Fills `search_tsv_lang` (PostgreSQL only) with the base's language configuration, for one document's
    chunks or for the whole base; `simple` empties it. The text is read twice, as written (the stemmer knows
    the language's accents) and folded (#3084), so an accented word is found by both spellings. SQLite has no
    such column: its in-process ranking reads the language from the base at search time, so a switch needs no
    refill there (S93-04)."""
    if get_settings().is_sqlite:
        return
    where = "knowledge_base_id = :base" + (" AND document_id = :document" if document_id else "")
    arguments: dict[str, Any] = {"base": base.id, "config": config_of(base.language)}
    if document_id:
        arguments["document"] = document_id
    expression = "NULL" if base.language == DEFAULT_LANGUAGE else LANGUAGE_TSV
    statement = f"UPDATE knowledge_chunks SET search_tsv_lang = {expression} WHERE {where}"  # noqa: S608 - constants
    if base.language == DEFAULT_LANGUAGE:
        arguments.pop("config")
    await session.execute(text(statement), arguments)


async def refill_language(org: str, base_id: str) -> None:
    """After a base changed language: its chunks are re-tokenised in place, not re-cut or re-embedded."""
    async with session_scope(orgs=[org]) as session:
        base = await session.get(KnowledgeBase, base_id)
        if base is not None:
            await fill_language(session, base)


async def reindex_base(org: str, base_id: str) -> int:
    """Rebuilds every ready document of a base (after a switch to `index`, or a new embedder), and signs
    the documents converted before signatures existed (S88-06)."""
    from .conversion import fill_signatures

    await fill_signatures(org, base_id)
    async with session_scope(orgs=[org]) as session:
        ids = list(
            (
                await session.execute(
                    select(KnowledgeDocument.id).where(
                        KnowledgeDocument.knowledge_base_id == base_id,
                        KnowledgeDocument.status.in_(READABLE_STATES),
                    )
                )
            ).scalars()
        )
        await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.knowledge_base_id == base_id))
    total = 0
    for document_id in ids:
        # One document the gateway cannot embed (a timeout after its retries, a refusal) leaves only
        # that document out of the index: the others are still rebuilt.
        try:
            total += await index_document(org, document_id)
        except Exception:
            logger.exception("knowledge.reindex.document_failed", org=org, base=base_id, document=document_id)
    return total


# ───────────────────────────── search ─────────────────────────────


def fuse(*rankings: list[str], k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal rank fusion: each ranking gives `1 / (k + rank)` to what it ranks."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def _one_seat_each(
    ordered: list[tuple[str, float]], documents: dict[str, str]
) -> tuple[list[tuple[str, float]], set[str]]:
    """These chunks with the best of each document ahead of the others, and which ones are ahead."""
    best: dict[str, str] = {}
    for key, _ in ordered:
        best.setdefault(documents.get(key, key), key)
    ahead = set(best.values())
    return [i for i in ordered if i[0] in ahead] + [i for i in ordered if i[0] not in ahead], ahead


def best_of(*rankings: list[str], k: int, documents: dict[str, str] | None = None) -> list[tuple[str, float]]:
    """The `k` best of the fusion, one per document (S88-34); the first of each ranking has a seat (S88-33).

    `documents` maps a chunk to its document. A document that says a thing three times took three of the five
    seats, and the one that answers was sixth: each document is given one seat, by its best chunk, and a
    second passage of one comes back only when there are fewer documents than seats.

    Two rankings that agree on middling chunks outweigh the one that is sure of its first: a question in one
    language whose answer is in another shares no word with it, so the chunk its meaning puts first is in one
    ranking only and fell behind chunks that merely share a word. Such a first takes the last seat of a chunk
    that is no ranking's first, unless its document is already seated. Below three seats the fusion stands:
    the seat would be the answer's."""
    seats, ahead = _one_seat_each(fuse(*rankings), documents or {})
    kept, rest = seats[:k], seats[k:]
    if k >= 3:
        firsts = {ranking[0] for ranking in rankings if ranking}
        for late in [item for item in rest if item[0] in firsts and item[0] in ahead]:
            given_up = next((item for item in reversed(kept) if item[0] not in firsts), None)
            if given_up is None:
                break
            kept.remove(given_up)
            kept.append(late)
    return sorted(kept, key=lambda item: (-item[1], item[0]))


async def _reranked(
    session: AsyncSession, bases: list[Any], query: str, rankings: list[list[str]], documents: dict[str, str]
) -> list[tuple[str, float]] | None:
    """The fusion's best passages in the order a reranking model gives them, one per document first (ADR
    0381); `None` without such a model, or when it is refused, slow or down: the search then answers as it
    does without one. The scores stay the fusion's."""
    reranker = get_reranker()
    fused = fuse(*rankings)
    read = get_settings().knowledge_rerank_candidates
    pool, rest = fused[:read], fused[read:]
    if reranker is None or not pool:
        return None
    why = await rerank.refusal(session, bases, get_settings().knowledge_rerank_model)
    if why is not None:
        logger.warning("knowledge.search.rerank_refused", model=reranker.model, reason=why)
        return None
    rows = await session.execute(
        select(KnowledgeChunk.id, KnowledgeChunk.text).where(KnowledgeChunk.id.in_([key for key, _ in pool]))
    )
    texts = {str(key): passage for key, passage in rows.tuples()}
    pool = [item for item in pool if item[0] in texts]
    try:
        async with asyncio.timeout(get_settings().knowledge_rerank_timeout_s):
            scores = await reranker.scores(query, [texts[key] for key, _ in pool])
    except (httpx.HTTPError, KeyError, TypeError, ValueError, TimeoutError) as error:
        logger.warning(
            "knowledge.search.rerank_failed",
            model=reranker.model,
            error=str(error)[:300] or type(error).__name__,
        )
        return None
    # `sorted` is stable: two passages of one score stay in the fusion's order.
    order = sorted(range(len(pool)), key=lambda at: -scores[at])
    # What the model did not read follows, in the fusion's order: a search may ask for more than that.
    return _one_seat_each([pool[at] for at in order] + rest, documents)[0]


async def _documents_of(session: AsyncSession, rankings: list[list[str]]) -> dict[str, str]:
    """The document of each candidate chunk."""
    keys = sorted({key for ranking in rankings for key in ranking})
    if not keys:
        return {}
    rows = await session.execute(
        select(KnowledgeChunk.id, KnowledgeChunk.document_id).where(KnowledgeChunk.id.in_(keys))
    )
    return {str(key): str(document) for key, document in rows.tuples()}


def bm25(
    query: str,
    documents: dict[str, str],
    *,
    k1: float = 1.2,
    b: float = 0.75,
    languages: dict[str, str] | None = None,
) -> list[str]:
    """Okapi BM25 over the given texts: the keys, best first (only those sharing a word).

    `languages` maps a key to the language of its base (S93-04): a text is counted with its language's
    light normal forms next to its words, and the query is read in every language present, so that a plural
    or a feminine finds its singular. Without it, the words alone, as before."""
    spoken = {DEFAULT_LANGUAGE, *(languages or {}).values()}
    terms = {term for language in spoken for term in tokenize(query, language)}
    if not terms or not documents:
        return []
    tokenised = {
        key: tokenize(body, (languages or {}).get(key, DEFAULT_LANGUAGE)) for key, body in documents.items()
    }
    average = sum(len(t) for t in tokenised.values()) / len(tokenised) or 1.0
    frequency = Counter(term for tokens in tokenised.values() for term in set(tokens) & terms)
    scored: list[tuple[float, str]] = []
    for key, tokens in tokenised.items():
        counts = Counter(tokens)
        score = 0.0
        for term in terms & counts.keys():
            idf = math.log(1 + (len(tokenised) - frequency[term] + 0.5) / (frequency[term] + 0.5))
            tf = counts[term]
            score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(tokens) / average))
        if score > 0:
            scored.append((score, key))
    return [key for _, key in sorted(scored, key=lambda item: (-item[0], item[1]))]


async def _full_text(
    session: AsyncSession,
    base_ids: list[str],
    query: str,
    documents: list[str] | None = None,
    languages: dict[str, str] | None = None,
) -> list[str]:
    """The full-text ranking. A base of the `simple` language is matched verbatim, as it always was. A base
    of another language is matched verbatim AND through its language's configuration, and its rank is the
    sum of the two `ts_rank_cd` (S93-04): a chunk with the very word ranks above one with only a form of
    it, and a chunk with only a form of it is still found. Bases of different languages are asked one
    group at a time and their candidates merged by that rank. "Verbatim" is word for word with the accents
    and the punctuation folded on both sides, the query by `words` and the stored `search_tsv` by
    `language.folded_sql` (#3084), as the in-process ranking does on SQLite."""
    # The question's content words only (S88-15): a stop word never drives the verbatim rank.
    terms = content_words(words(query))
    if not terms:
        return []
    only = " AND document_id IN :docs" if documents is not None else ""
    groups: dict[str, list[str]] = {}
    for base_id in base_ids:
        groups.setdefault((languages or {}).get(base_id, DEFAULT_LANGUAGE), []).append(base_id)
    ranked: list[tuple[float, str]] = []
    for language, members in sorted(groups.items()):
        if language == DEFAULT_LANGUAGE:
            statement = text(
                "SELECT id, ts_rank_cd(search_tsv, q) AS rank "  # noqa: S608 - `only` is a constant
                "FROM knowledge_chunks, to_tsquery('simple', :q) AS q "
                f"WHERE knowledge_base_id IN :bases{only} AND search_tsv @@ q "
                "ORDER BY rank DESC, id LIMIT :n"
            ).bindparams(bindparam("bases", expanding=True))
            arguments: dict[str, Any] = {"q": " | ".join(terms), "bases": members, "n": CANDIDATES}
        else:
            own = query_terms(query)
            if not own:
                continue
            statement = text(
                "SELECT id, ts_rank_cd(search_tsv, qs) "  # noqa: S608 - `only` is a constant
                "+ coalesce(ts_rank_cd(search_tsv_lang, ql), 0) AS rank "
                "FROM knowledge_chunks, to_tsquery('simple', :q) AS qs, "
                "to_tsquery(CAST(:config AS regconfig), :ql) AS ql "
                f"WHERE knowledge_base_id IN :bases{only} AND (search_tsv @@ qs OR search_tsv_lang @@ ql) "
                "ORDER BY rank DESC, id LIMIT :n"
            ).bindparams(bindparam("bases", expanding=True))
            arguments = {
                "q": " | ".join(terms),
                "ql": " | ".join(own),
                "config": config_of(language),
                "bases": members,
                "n": CANDIDATES,
            }
        if documents is not None:
            statement = statement.bindparams(bindparam("docs", expanding=True))
            arguments["docs"] = documents
        ranked += [(float(row[1] or 0.0), str(row[0])) for row in await session.execute(statement, arguments)]
    ranked.sort(key=lambda item: (-item[0], item[1]))
    return [key for _, key in ranked[:CANDIDATES]]


async def _nearest(
    session: AsyncSession,
    base_ids: list[str],
    vector: list[float],
    model: str,
    documents: list[str] | None = None,
) -> list[str]:
    """The chunks nearest to the query's vector, among those the same model embedded (#2854): two models of
    one dimension give vectors of the same shape that mean nothing to each other."""
    only = " AND document_id IN :docs" if documents is not None else ""
    statement = text(
        "SELECT id FROM knowledge_chunks "  # noqa: S608 - `only` is a constant
        f"WHERE knowledge_base_id IN :bases{only} AND embedding_vec IS NOT NULL "
        "AND embedding_model = :model AND vector_dims(embedding_vec) = :dims "
        "ORDER BY embedding_vec <=> CAST(:v AS vector), id LIMIT :n"
    ).bindparams(bindparam("bases", expanding=True))
    arguments: dict[str, Any] = {
        "bases": base_ids,
        "model": model,
        "dims": len(vector),
        "v": _vector_literal(vector),
        "n": CANDIDATES,
    }
    if documents is not None:
        statement = statement.bindparams(bindparam("docs", expanding=True))
        arguments["docs"] = documents
    rows = await session.execute(statement, arguments)
    return [str(row[0]) for row in rows]


async def _embedded_by_another_model(
    session: AsyncSession, base_ids: list[str], model: str, documents: list[str] | None = None
) -> list[str]:
    """The bases among these that hold vectors another model computed (#2854): their chunks are ranked by
    words alone until the base is reindexed, and the search says so (`lexical_only`)."""
    # The vector is in `embedding_vec` where pgvector gave the chunks that column, else in `embedding` (JSON):
    # SQLite, and a PostgreSQL without the extension.
    column = literal_column("embedding_vec") if await has_vector_column(session) else KnowledgeChunk.embedding
    statement = (
        select(KnowledgeChunk.knowledge_base_id)
        .where(
            KnowledgeChunk.knowledge_base_id.in_(base_ids),
            column.isnot(None),
            KnowledgeChunk.embedding_model.is_distinct_from(model),
        )
        .distinct()
    )
    if documents is not None:
        statement = statement.where(KnowledgeChunk.document_id.in_(documents))
    return sorted(str(base) for base in (await session.execute(statement)).scalars())


async def to_reindex(session: AsyncSession, base_id: str, embedder: Embedder | None = None) -> bool:
    """Whether a base holds vectors another model than the deployment's computed (#2854): its search ranks
    them by words alone, and its page and index report say "to reindex" until a reindex records the model.
    False without an embedder, whose search compares no vector at all."""
    embedder = embedder if embedder is not None else get_embedder()
    if embedder is None:
        return False
    model = str(getattr(embedder, "model", "") or "")
    return bool(await _embedded_by_another_model(session, [base_id], model))


async def _in_process(
    session: AsyncSession,
    base_ids: list[str],
    query: str,
    embedder: Embedder | None,
    documents: list[str] | None = None,
    languages: dict[str, str] | None = None,
) -> tuple[list[list[str]], bool]:
    """The rankings, and whether the query could not be embedded though it should have been."""
    statement = select(
        KnowledgeChunk.id,
        KnowledgeChunk.text,
        KnowledgeChunk.embedding,
        KnowledgeChunk.knowledge_base_id,
        KnowledgeChunk.embedding_model,
    ).where(KnowledgeChunk.knowledge_base_id.in_(base_ids))
    if documents is not None:
        statement = statement.where(KnowledgeChunk.document_id.in_(documents))
    read = list((await session.execute(statement)).tuples())
    found = [(i, t, e, b) for i, t, e, b, _ in read]
    model = getattr(embedder, "model", None)
    # A vector another model computed is not compared with the query's (#2854): its chunk is ranked by words.
    rows = [(i, t, e if m == model else None) for i, t, e, _, m in read]
    # Only the chunks of a base with a language are named: the others are read as `simple`.
    spoken = {
        str(i): (languages or {})[b]
        for i, _, _, b in found
        if (languages or {}).get(b, DEFAULT_LANGUAGE) != DEFAULT_LANGUAGE
    }
    vector = await _query_vector(embedder, query) if embedder is not None else None
    if vector is None:
        return [
            await offload.run(_lexical, query, [(str(i), t) for i, t, _ in rows], spoken)
        ], embedder is not None
    return (
        list(
            await offload.run(
                _rankings, query, vector, [(str(i), t, list(e) if e else None) for i, t, e in rows], spoken
            )
        ),
        False,
    )


async def _query_vector(embedder: Embedder, query: str) -> list[float] | None:
    """The query's embedding, or `None` when the gateway refuses or fails it.

    A search then ranks by its words alone: a refused embedding (a 422 from the gateway, seen on real
    queries) must not turn a run's knowledge search into a 500, nor a gateway that answers slowly
    (or a quota read as a 429 and retried) hold a turn: the wait ends at `QUERY_DEADLINE`.
    """
    try:
        async with asyncio.timeout(QUERY_DEADLINE):
            (vector,) = await embedder.embed([query])
    except (httpx.HTTPError, KeyError, ValueError, TimeoutError) as error:
        logger.warning(
            "knowledge.search.embedding_failed",
            error=str(error)[:300] or type(error).__name__,
            query_chars=len(query),
        )
        return None
    return vector


def _lexical(query: str, rows: list[tuple[str, str]], languages: dict[str, str] | None = None) -> list[str]:
    return bm25(query, dict(rows), languages=languages)[:CANDIDATES]


def _rankings(
    query: str,
    vector: list[float],
    rows: list[tuple[str, str, list[float] | None]],
    languages: dict[str, str] | None = None,
) -> list[list[str]]:
    """The two in-process rankings (BM25, cosine): CPU-bound, so run in the worker process."""
    scored = sorted(((cosine(vector, e), i) for i, _, e in rows if e), key=lambda item: (-item[0], item[1]))
    return [
        _lexical(query, [(i, t) for i, t, _ in rows], languages),
        [k for score, k in scored[:CANDIDATES] if score > 0],
    ]


async def search(
    session: AsyncSession,
    bases: list[Any],
    query: str,
    *,
    k: int = 5,
    embedder: Embedder | None = None,
    documents: list[str] | None = None,
    served_only: bool = True,
) -> SearchResult:
    """The `k` best chunks of these bases for `query`, one per document while there are enough documents
    (`best_of`), each with what a citation needs.

    `served_only` (the default, every door an agent or a person searches through) reads `index` bases only;
    the eval and the audit read any indexed base, a `files` base its curator indexed included (S88-07).

    `documents`, when given, limits the search to those documents (a discussion's files, ADR 0237):
    the restriction is in the candidate queries, so it cannot be a post-filter that starves the ranking."""
    embedder = embedder if embedder is not None else get_embedder()
    mode = await search_mode(session, embedder)
    by_id = {
        base.id: base for base in bases if (base.serving_mode == "index" if served_only else is_indexed(base))
    }
    if not by_id or not query.strip() or documents == []:
        return SearchResult(mode=mode)
    base_ids = sorted(by_id)
    languages = {base.id: str(getattr(base, "language", None) or DEFAULT_LANGUAGE) for base in by_id.values()}
    # The model that embeds the query: only the vectors it computed are compared with it (#2854).
    model = str(getattr(embedder, "model", "") or "")
    lexical_only = False
    if mode == IN_PROCESS:
        rankings, lexical_only = await _in_process(session, base_ids, query, embedder, documents, languages)
    else:
        rankings = [await _full_text(session, base_ids, query, documents, languages)]
        vector = await _query_vector(embedder, query) if mode == HYBRID and embedder is not None else None
        if vector is not None:
            rankings.append(await _nearest(session, base_ids, vector, model, documents))
        else:
            lexical_only = mode == HYBRID
    if embedder is not None and mode != FULL_TEXT and not lexical_only:
        stale = await _embedded_by_another_model(session, base_ids, model, documents)
        if stale:
            # Their chunks were ranked by words alone: the search says so, as when the query is not embedded.
            logger.warning("knowledge.search.embedded_by_another_model", bases=stale, model=model)
            lexical_only = True
    wanted = max(1, min(k, 20))
    owners = await _documents_of(session, rankings)
    reranked = await _reranked(session, list(by_id.values()), query, rankings, owners)
    best = best_of(*rankings, k=wanted, documents=owners) if reranked is None else reranked[:wanted]
    if not best:
        return SearchResult(mode=mode, lexical_only=lexical_only)
    chunks = {
        row.id: (row, document)
        for row, document in (
            await session.execute(
                select(KnowledgeChunk, KnowledgeDocument)
                .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
                .where(KnowledgeChunk.id.in_([key for key, _ in best]))
            )
        ).tuples()
    }
    lifecycles = await _lifecycles(session, sorted({document.id for _, document in chunks.values()}))
    disputes = await _disputes(session, chunks) if get_settings().knowledge_disputed_hits else {}
    hits = []
    for key, score in best:
        row, document = chunks[key]
        status, out_of_date = lifecycles.get(document.id, ("stable", False))
        hits.append(
            Hit(
                knowledge_base=by_id[row.knowledge_base_id].slug,
                document_id=document.id,
                document=document.title,
                filename=document.filename,
                heading_path=list(row.heading_path or []),
                excerpt=excerpt_of(row.body, query),
                score=round(score, 6),
                status=status,
                stale=out_of_date,
                disputed=disputes.get(key, []),
                read_by=dict(row.read_by) if row.read_by else None,
            )
        )
    return SearchResult(mode=mode, hits=hits, lexical_only=lexical_only, reranked=reranked is not None)


async def _disputes(session: AsyncSession, chunks: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    """For each hit chunk, the open conflicts one of whose sentences it holds: what the other side says,
    where, and of what (S88-13). A dismissed, accepted or resolved conflict is not carried."""
    from .conflicts import occurs, open_for_documents

    found: dict[str, list[dict[str, str]]] = {}
    conflicts = await open_for_documents(session, sorted({document.id for _, document in chunks.values()}))
    for key, (row, document) in chunks.items():
        for conflict in conflicts:
            for mine, quote, other, section in (
                (conflict.document_a_id, conflict.quote_a, conflict.filename_b, conflict.section_b),
                (conflict.document_b_id, conflict.quote_b, conflict.filename_a, conflict.section_a),
            ):
                if mine == document.id and occurs(quote, row.body):
                    found.setdefault(key, []).append(
                        {"filename": other, "section": section, "subject": conflict.subject}
                    )
    return found


#: Words too short to say what a question is about (articles, prepositions, in any language).
_SHORT = 3


def excerpt_of(body: str, query: str, limit: int = EXCERPT) -> str:
    """The part of a chunk a hit shows (S88-19): `limit` characters around the sentence that shares the most
    of the question's words (accents and case aside), not the chunk's first characters, which left out an
    answer sitting in its second half. A chunk that fits is shown whole; with no shared word, its start.
    A cut is marked with an ellipsis at that end."""
    if len(body) <= limit:
        return body
    wanted = {w for w in words(query) if len(w) > _SHORT}
    best, best_score = 0, 0
    start = 0
    for line in re.split(r"(?<=[.!?;:])\s+|\n", body):
        found = body.find(line, start) if line else -1
        if found < 0:
            continue
        start = found + len(line)
        score = len(wanted & set(words(line)))
        if score > best_score:
            best, best_score = found, score
    if best_score == 0:
        return body[: limit - 1].rstrip() + "…"
    # Centre the sentence, then keep the window inside the chunk.
    sentence_end = body.find("\n", best)
    sentence_end = len(body) if sentence_end < 0 else sentence_end
    middle = (best + min(sentence_end, best + limit)) // 2
    left = max(0, min(middle - limit // 2, len(body) - limit))
    right = left + limit
    shown = body[left:right]
    return ("…" if left > 0 else "") + shown.strip() + ("…" if right < len(body) else "")


async def _lifecycles(session: AsyncSession, document_ids: list[str]) -> dict[str, tuple[str, bool]]:
    """Each document's `(status, stale)` from its OKF header. Only the head of each markdown is read
    (`okf.HEAD_CHARS`, as a listing does), once per document however many of its chunks were hit."""
    if not document_ids:
        return {}
    now = utcnow()
    found: dict[str, tuple[str, bool]] = {}
    for document_id, head in (
        await session.execute(
            select(KnowledgeDocument.id, func.substr(KnowledgeDocument.markdown, 1, okf.HEAD_CHARS)).where(
                KnowledgeDocument.id.in_(document_ids)
            )
        )
    ).tuples():
        lifecycle = okf.lifecycle(head, now) if head else None
        if lifecycle is not None:
            found[str(document_id)] = (str(lifecycle["status"]), bool(lifecycle["stale"]))
    return found


def _headings(text: str) -> list[str]:
    return [" ".join(part.split()).casefold() for part in text.split(">") if part.strip()]


def in_section(heading_path: list[str], section: str) -> bool:
    """Whether a hit lies under a section named by its headings: the names follow one another somewhere
    in the hit's heading path, so a chunk of a subsection is in its parent section too."""
    wanted, path = _headings(section), [" ".join(h.split()).casefold() for h in heading_path]
    return bool(wanted) and any(
        path[i : i + len(wanted)] == wanted for i in range(len(path) - len(wanted) + 1)
    )


#: A document of a base as an eval set names it: its id, its file name and its title.
Named = tuple[str, str, str]


async def named_documents(session: AsyncSession, base_id: str) -> list[Named]:
    """Every document of a base, whatever its status: an eval set may name one still being converted."""
    rows = await session.execute(
        select(KnowledgeDocument.id, KnowledgeDocument.filename, KnowledgeDocument.title).where(
            KnowledgeDocument.knowledge_base_id == base_id
        )
    )
    return [(str(doc_id), str(filename), str(title)) for doc_id, filename, title in rows.tuples()]


def designated(name: str, documents: list[Named]) -> list[str]:
    """The ids of the documents an expected name designates (S88-21): those bearing it as their file name
    or, when none does, as their title. One id resolves the name; none leaves it unknown; more than one
    leaves it ambiguous, and an ambiguous name counts for no document."""
    by_file = [doc_id for doc_id, filename, _ in documents if filename == name]
    by_title = [doc_id for doc_id, _, title in documents if title == name]
    return list(dict.fromkeys(by_file or by_title))


def unresolved_names(names: list[str], documents: list[Named]) -> list[str]:
    """Why each name that does not designate exactly one document of the base is refused, once a name."""
    problems: list[str] = []
    for name in dict.fromkeys(names):
        ids = designated(name, documents)
        if not ids:
            problems.append(f"`{name}` names no document of the base")
        elif len(ids) > 1:
            problems.append(f"`{name}` is the title of {len(ids)} documents: name one by its file name")
    return problems


async def evaluate(session: AsyncSession, base: Any, *, k: int = 5) -> dict[str, Any]:
    """Runs the base's eval set: for each question, are the expected documents in the top `k`?

    recall@k = expected documents found in the top `k` hits / expected documents, over all questions.
    hit@1 = questions whose first hit is an expected document / questions: what a reader who stops at the
    first passage gets. section recall = questions whose expected section (when the case names one) holds
    a top-`k` hit of an expected document / questions that name one: whether the right part of the right
    document is found, not only the document.

    A document is named by its file name, or by its title when only one document bears it; each name is
    resolved once to a document id and every count is over sets of ids (S88-21): one document named by
    its file name and its title counts once, and another document sharing its title is not it. A name
    that no longer designates exactly one document (deleted since, or a title now shared) counts as an
    expected document not found, and the case lists it under `unresolved`.
    """
    documents = await named_documents(session, base.id)
    cases: list[dict[str, Any]] = []
    expected_total = found_total = first_total = sectioned = section_total = 0
    mode = IN_PROCESS
    reranked = bool(base.eval_set)
    for case in base.eval_set or []:
        result = await search(session, [base], str(case.get("question", "")), k=k, served_only=False)
        mode = result.mode
        reranked = reranked and result.reranked
        expected = [str(name) for name in case.get("expected", [])]
        resolved = {name: designated(name, documents) for name in expected}
        ids = {name: found[0] for name, found in resolved.items() if len(found) == 1}
        unresolved = [name for name in dict.fromkeys(expected) if name not in ids]
        wanted = set(ids.values())
        returned = {hit.document_id for hit in result.hits}
        expected_total += len(wanted) + len(unresolved)
        found_total += len(wanted & returned)
        first = result.hits[0] if result.hits else None
        first_total += first is not None and first.document_id in wanted
        section = str(case.get("section") or "").strip() or None
        section_found: bool | None = None
        if section is not None:
            sectioned += 1
            section_found = any(
                hit.document_id in wanted and in_section(hit.heading_path, section) for hit in result.hits
            )
            section_total += section_found
        cases.append(
            {
                "question": case.get("question", ""),
                "expected": expected,
                "found": [name for name in expected if ids.get(name) in returned],
                "unresolved": unresolved,
                "returned": list(dict.fromkeys(hit.filename for hit in result.hits)),
                "first": first.filename if first is not None else None,
                "section": section,
                "section_found": section_found,
            }
        )
    return {
        "k": k,
        "recall": round(found_total / expected_total, 4) if expected_total else None,
        "hit_at_1": round(first_total / len(cases), 4) if cases else None,
        "section_recall": round(section_total / sectioned, 4) if sectioned else None,
        "mode": mode,
        # Every question's passages were ordered by the reranking model: two scores compare only if both were.
        "reranked": reranked,
        "cases": cases,
        "ran_at": utcnow().isoformat(),
    }
