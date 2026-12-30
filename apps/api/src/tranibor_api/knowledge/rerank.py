# SPDX-License-Identifier: Apache-2.0
"""A reranking model reads the question and each of the best passages, and orders them (ADR 0381, S88-35).

The two rankings of the index judge a passage without the question: one counts its words, the other compares
two vectors computed apart. A reranking model reads both together, in whatever languages they are written.

Off unless `TRANIBOR_KNOWLEDGE_RERANK_MODEL` names a model of the gateway. The passages go to that model, so
the organisation's catalogue must enable it for the `rerank` usage and its rules must admit it for the data
class of every base searched. A model that is refused, slow or down costs nothing but its order: the search
answers as it does without one, and `reranked` says so.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import replace
from typing import Any, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.data_classes import refusal as class_refusal

from ..config import Settings, get_settings
from ..db.models import KnowledgeBase, ModelCatalogueRow, Organization
from .embeddings import words

USAGE = "rerank"
#: The most characters of a passage and of a question the model is sent. A small reranker reads 512 tokens,
#: question included, and a server that gets one more may refuse all the passages (413) where the gateway
#: forbids it to cut: LiteLLM does. On two real bases 800 characters are at most 400 tokens, and order as
#: well as 1,200.
PASSAGE_CHARS = 800
QUESTION_CHARS = 400


class Reranker(Protocol):
    model: str

    async def scores(self, query: str, passages: list[str]) -> list[float]: ...


class FakeReranker:
    """Deterministic: the share of the question's words the passage holds. Never a claim about quality."""

    model = "fake/shared-words"

    async def scores(self, query: str, passages: list[str]) -> list[float]:
        asked = set(words(query))
        return [len(asked & set(words(passage))) / max(1, len(asked)) for passage in passages]


class GatewayReranker:
    """`POST /v1/rerank` on the gateway, with the platform's key. One try: a search is part of a person's
    turn, and the order without a model is a fair answer."""

    def __init__(
        self,
        base_url: str,
        key: str,
        model: str,
        *,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.key = key
        self.model = model
        self.timeout = timeout
        self.transport = transport

    async def scores(self, query: str, passages: list[str]) -> list[float]:
        """One score per passage, in the order given; `ValueError` when the answer does not score each."""
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            response = await client.post(
                f"{self.base_url}/v1/rerank",
                headers={"Authorization": f"Bearer {self.key}"},
                json={
                    "model": self.model,
                    "query": query[:QUESTION_CHARS],
                    "documents": [passage[:PASSAGE_CHARS] for passage in passages],
                    "top_n": len(passages),
                    "return_documents": False,
                },
            )
        response.raise_for_status()
        body = response.json()
        results = body.get("results") if isinstance(body, dict) else None
        found: dict[int, float] = {}
        for entry in results if isinstance(results, list) else []:
            found[int(entry["index"])] = float(entry["relevance_score"])
        if set(found) != set(range(len(passages))) or not all(map(math.isfinite, found.values())):
            raise ValueError(f"the reranking model scored {len(found)} of {len(passages)} passages")
        return [found[index] for index in range(len(passages))]


def get_reranker(settings: Settings | None = None) -> Reranker | None:
    """The reranking model of this deployment, or `None`: then the fusion's order is the answer's."""
    settings = settings or get_settings()
    if not settings.knowledge_rerank_model:
        return None
    if settings.fakes:
        return FakeReranker()
    if not settings.gateway_master_key:
        return None
    return GatewayReranker(
        settings.gateway_url,
        settings.gateway_master_key,
        settings.knowledge_rerank_model,
        timeout=settings.knowledge_rerank_timeout_s,
    )


async def refusal(session: AsyncSession, bases: Iterable[KnowledgeBase], model: str) -> str | None:
    """Why `model` may not read the passages of these bases, or `None`."""
    from ..services import data_classes, data_policy
    from ..services.model_catalogue import load_policy, model_facts

    by_org: dict[str, list[Any]] = {}
    for base in bases:
        by_org.setdefault(base.org_id, []).append(base)
    for org_id, owned in sorted(by_org.items()):
        row = (
            await session.execute(
                select(ModelCatalogueRow).where(
                    ModelCatalogueRow.org_id == org_id, ModelCatalogueRow.model_name == model
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return f"the model `{model}` is not in the organisation's catalogue (/admin/models)"
        # A base is the organisation's, not one project's: only an enabled model reads it (ADR 0384).
        why = (await load_policy(session, org_id, project=None)).check(model, usage=USAGE)
        if why:
            return why
        organisation = await session.get(Organization, org_id)
        if organisation is None:
            return "the organisation is gone"
        rules = data_policy.load_policy(organisation)["rules"]
        default = data_classes.default_class(organisation.settings)
        facts = replace(model_facts(row), model_name=model)
        for base in owned:
            klass, _ = data_classes.knowledge_base_class(base, default)
            why = class_refusal(facts, klass, f"the knowledge base `{base.slug}`", rules)
            if why:
                return why
    return None
