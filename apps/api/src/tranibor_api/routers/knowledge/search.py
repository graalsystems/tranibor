# SPDX-License-Identifier: Apache-2.0
"""Searching a knowledge base, its index and its evaluation set (ADR 0051)."""

from __future__ import annotations

from dataclasses import asdict
from functools import partial

from fastapi import status
from sqlalchemy import func, select

from ...audit import record
from ...db.models import KnowledgeChunk, KnowledgeDocument
from ...deps import Db, Me
from ...errors import conflict, unprocessable, upstream
from ...knowledge.access import (
    KnowledgeAction,
)
from ...knowledge.backends import router as backends
from ...knowledge.backends.base import IndexMisconfiguredError
from ...knowledge.conversion import conversions
from ...knowledge.index import evaluate, is_indexed, named_documents, reindex_base, unresolved_names
from ...knowledge.principals import reader_of_user
from ...schemas.knowledge import (
    KnowledgeBaseDto,
    KnowledgeEvalSet,
    KnowledgeSearchRequest,
    KnowledgeSearchResult,
)
from ._common import _base, _dto, _member, _require
from ._router import Slug, router


@router.post(
    "/orgs/{org}/knowledge/{slug}/search",
    response_model=KnowledgeSearchResult,
    operation_id="searchKnowledgeBase",
)
async def search_knowledge_base(
    org: str, slug: Slug, body: KnowledgeSearchRequest, session: Db, principal: Me
) -> KnowledgeSearchResult:
    """The hybrid search of an `index` base, with its citations — what `knowledge_search` gives agents."""
    _member(principal, org)
    base = await _base(session, principal, org, slug)
    if base.serving_mode != "index":
        raise conflict(f"knowledge base `{slug}` is served as files: it has no index to search")
    reader = await reader_of_user(session, base.org_id, principal.user_id)
    try:
        # Strict: whoever searches in the console is told when an external index is misconfigured.
        result = await backends.search(session, [base], body.query, k=body.k, reader=reader, strict=True)
    except IndexMisconfiguredError as error:
        raise upstream("knowledge index", error.message) from error
    return KnowledgeSearchResult.model_validate(
        {
            "mode": result.mode,
            "hits": [asdict(h) for h in result.hits],
            "unavailable": result.unavailable,
            "lexical_only": result.lexical_only,
            "reranked": result.reranked,
        }
    )


@router.post(
    "/orgs/{org}/knowledge/{slug}/reindex",
    response_model=KnowledgeBaseDto,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="reindexKnowledgeBase",
)
async def reindex_knowledge_base(org: str, slug: Slug, session: Db, principal: Me) -> KnowledgeBaseDto:
    """Cuts and embeds every ready document again, in the background (after pgvector was installed,
    or the embedding model changed)."""
    base = await _base(session, principal, org, slug)
    _require(principal, org, base, KnowledgeAction.EDIT)
    backends.require(base, "reindex")
    if not is_indexed(base):
        raise conflict(
            f"knowledge base `{slug}` is not indexed: switch it to `index`, or index it (`indexed`)"
        )
    dto = await _dto(session, principal, org, base, with_documents=True)
    await record(
        session,
        principal,
        "knowledge.reindex",
        org_id=base.org_id,
        target_type="knowledge_base",
        target_id=base.id,
    )
    await session.commit()
    conversions.spawn("reindex", partial(reindex_base, org, base.id))
    return dto


@router.put(
    "/orgs/{org}/knowledge/{slug}/eval",
    response_model=KnowledgeBaseDto,
    operation_id="putKnowledgeEvalSet",
)
async def put_knowledge_eval_set(
    org: str, slug: Slug, body: KnowledgeEvalSet, session: Db, principal: Me
) -> KnowledgeBaseDto:
    """The base's eval set: questions, and the documents expected to answer each. Each expected name must
    designate exactly one document of the base, by its file name or by a title no other document bears
    (S88-21): an unknown or ambiguous name is refused, named, and nothing is saved."""
    base = await _base(session, principal, org, slug)
    _require(principal, org, base, KnowledgeAction.EDIT)
    backends.require(base, "evaluate")
    names = [name for case in body.cases for name in case.expected]
    problems = unresolved_names(names, await named_documents(session, base.id))
    if problems:
        raise unprocessable(f"the eval set names documents it cannot resolve: {'; '.join(problems)}")
    base.eval_set = [case.model_dump() for case in body.cases]
    base.eval_result = None
    await session.flush()
    await record(
        session,
        principal,
        "knowledge.eval_set.update",
        org_id=base.org_id,
        target_type="knowledge_base",
        target_id=base.id,
        cases=len(body.cases),
    )
    return await _dto(session, principal, org, base)


@router.post(
    "/orgs/{org}/knowledge/{slug}/eval/run",
    response_model=KnowledgeBaseDto,
    operation_id="runKnowledgeEval",
)
async def run_knowledge_eval(org: str, slug: Slug, session: Db, principal: Me) -> KnowledgeBaseDto:
    """Runs the eval set against the index: recall@5, per question. Shown on the base's page."""
    base = await _base(session, principal, org, slug)
    _require(principal, org, base, KnowledgeAction.EDIT)
    backends.require(base, "evaluate")
    if not is_indexed(base):
        raise conflict(f"knowledge base `{slug}` is not indexed: it has no index to evaluate")
    if not base.eval_set:
        raise unprocessable("the eval set is empty: give questions and their expected documents first")
    result = await evaluate(session, base, k=5)
    # Indexing is asynchronous (conversion, then chunking): a document still `pending` or `converting` is
    # not in the index yet, so a score taken now undercounts. Say so, instead of a bare 0.
    counted = await session.execute(
        select(KnowledgeDocument.status, func.count())
        .where(
            KnowledgeDocument.knowledge_base_id == base.id,
            KnowledgeDocument.status.in_(("pending", "converting")),
        )
        .group_by(KnowledgeDocument.status)
    )
    waiting = dict(counted.tuples().all())
    # A base with no passage answers nothing, whatever the questions: say that, and why when it is known,
    # instead of a recall of 0.0 that reads as a poor index (#3370).
    passages = int(
        (
            await session.execute(
                select(func.count(KnowledgeChunk.id)).where(KnowledgeChunk.knowledge_base_id == base.id)
            )
        ).scalar_one()
    )
    failed = int(
        (
            await session.execute(
                select(func.count(KnowledgeDocument.id)).where(
                    KnowledgeDocument.knowledge_base_id == base.id, KnowledgeDocument.status == "index_failed"
                )
            )
        ).scalar_one()
    )
    result["passages"] = passages
    result["index_failed"] = failed
    result["indexing"] = {
        "in_progress": bool(waiting),
        "pending": waiting.get("pending", 0),
        "converting": waiting.get("converting", 0),
    }
    base.eval_result = result
    await session.flush()
    await record(
        session,
        principal,
        "knowledge.eval",
        org_id=base.org_id,
        target_type="knowledge_base",
        target_id=base.id,
        recall=base.eval_result["recall"],
    )
    return await _dto(session, principal, org, base)
