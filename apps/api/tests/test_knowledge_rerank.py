# SPDX-License-Identifier: Apache-2.0
"""A reranking model orders a search's passages (ADR 0381, S88-35): off by default, admitted by the
organisation, and never a reason for a search to fail."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from tranibor_api.config import get_settings
from tranibor_api.knowledge import index
from tranibor_api.knowledge.rerank import GatewayReranker, get_reranker

MODEL = "platform/rerank"
BASE = "/api/v1/orgs/northwind/knowledge"
#: What an administrator declares of a model that runs on the organisation's own machines.
HOSTED_HERE = {"retention_days": 0, "training_use": False, "assurance": "contract"}
QUESTION = "firewall logs"
#: Three documents that all answer by their words; `zones` twice, in two sections.
DOCUMENTS = {
    "zones.md": "# Zones\n\nThe firewall logs of a zone.\n\n# Owners\n\nWho reads the firewall logs.\n",
    "retention.md": "# Retention\n\nThe firewall logs are kept 90 days.\n",
    "runbook.md": "# Runbook\n\nLook at the firewall logs first.\n",
}


async def _indexed_base() -> None:
    """An indexed base, its documents already converted: nothing here is about conversion."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        base = KnowledgeBase(
            org_id=org.id, slug="framework", name="Framework", scope="org", serving_mode="index"
        )
        session.add(base)
        await session.flush()
        documents = [
            KnowledgeDocument(
                org_id=org.id, knowledge_base_id=base.id, filename=name, title=name.removesuffix(".md"),
                mime="text/markdown", size_bytes=1, digest=f"sha256:{name}", markdown=text, status="ready",
                source_version="v1",
            )
            for name, text in DOCUMENTS.items()
        ]  # fmt: skip
        session.add_all(documents)
        await session.flush()
        ids = [document.id for document in documents]
    for document_id in ids:
        await index.index_document("northwind", document_id)


class Last:
    """Prefers what the fusion put last, whatever it says: the order can only be the model's."""

    model = MODEL

    def __init__(self) -> None:
        self.asked: list[list[str]] = []

    async def scores(self, query: str, passages: list[str]) -> list[float]:
        self.asked.append(passages)
        return [float(at) for at in range(len(passages))]


async def _enable(usages: list[str], **fields: Any) -> None:
    """The model in the organisation's catalogue, as an administrator left it."""
    from sqlalchemy import select
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        settled = {
            "input_per_1k_override": 0.0,
            "output_per_1k_override": 0.0,
            "data_handling_override": HOSTED_HERE,
            **fields,
        }
        session.add(
            ModelCatalogueRow(org_id=org.id, model_name=MODEL, enabled=True, usages=usages, **settled)
        )


async def _search(client: AsyncClient, k: int = 5) -> dict[str, Any]:
    response = await client.post(f"{BASE}/framework/search", json={"query": QUESTION, "k": k})
    assert response.status_code == 200, response.text
    return dict(response.json())


@pytest.fixture
def reranker(monkeypatch: pytest.MonkeyPatch) -> Last:
    last = Last()
    monkeypatch.setattr(get_settings(), "knowledge_rerank_model", MODEL)
    monkeypatch.setattr(index, "get_reranker", lambda: last)
    return last


def test_no_model_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert get_settings().knowledge_rerank_model == "" and get_reranker() is None
    monkeypatch.setattr(get_settings(), "knowledge_rerank_model", MODEL)
    assert get_reranker() is not None


async def test_the_model_orders_the_passages_and_a_document_keeps_one_seat(
    client: AsyncClient, admin: str, reranker: Last
) -> None:
    await _indexed_base()
    plain = await _search(client)
    assert plain["reranked"] is False and reranker.asked == [], "not in the catalogue: nothing is sent"

    await _enable(["rerank"])
    ordered = await _search(client)
    assert ordered["reranked"] is True
    (passages,) = reranker.asked
    files = [hit["filename"] for hit in ordered["hits"]]
    assert len(passages) == 4 and passages[-1].startswith(files[0]), "the fusion's last is the first"
    assert set(files[:3]) == set(DOCUMENTS) and files[3] == "zones.md"


async def test_the_model_reads_only_the_best_candidates(
    client: AsyncClient, admin: str, reranker: Last, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _indexed_base()
    await _enable(["rerank"])
    monkeypatch.setattr(get_settings(), "knowledge_rerank_candidates", 2)
    answered = (await _search(client))["hits"]
    assert [len(passages) for passages in reranker.asked] == [2]
    assert len(answered) == 4, "what it did not read follows"


@pytest.mark.parametrize("why", ["usage", "price", "class"])
async def test_a_model_the_organisation_does_not_admit_is_sent_nothing(
    client: AsyncClient, admin: str, reranker: Last, why: str
) -> None:
    await _indexed_base()
    plain = await _search(client)
    missing = {"price": {"input_per_1k_override": None}, "class": {"data_handling_override": None}}
    await _enable(["agent"] if why == "usage" else ["rerank"], **missing.get(why, {}))
    assert await _search(client) == plain
    assert reranker.asked == []


@pytest.mark.parametrize("failure", ["down", "short", "slow"])
async def test_a_model_that_fails_leaves_the_fusion_s_answer(
    client: AsyncClient, admin: str, reranker: Last, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    await _indexed_base()
    plain = await _search(client)
    await _enable(["rerank"])

    async def scores(query: str, passages: list[str]) -> list[float]:
        if failure == "down":
            raise httpx.ConnectError("no route")
        if failure == "short":
            raise ValueError("scored 1 of 5")
        await asyncio.sleep(5)
        return [0.0] * len(passages)

    monkeypatch.setattr(reranker, "scores", scores)
    monkeypatch.setattr(get_settings(), "knowledge_rerank_timeout_s", 0.05)
    assert await _search(client) == plain


async def test_an_eval_says_whether_its_passages_were_reranked(
    client: AsyncClient, admin: str, reranker: Last
) -> None:
    await _indexed_base()
    cases = {"cases": [{"question": QUESTION, "expected": ["zones.md"]}]}
    assert (await client.put(f"{BASE}/framework/eval", json=cases)).status_code == 200
    first = (await client.post(f"{BASE}/framework/eval/run")).json()["eval_result"]
    await _enable(["rerank"])
    second = (await client.post(f"{BASE}/framework/eval/run")).json()["eval_result"]
    assert (first["reranked"], second["reranked"]) == (False, True)


async def test_the_gateway_answers_in_its_order_and_the_scores_come_back_in_ours() -> None:
    seen: dict[str, Any] = {}

    def answer(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content), path=request.url.path)
        return httpx.Response(
            200,
            json={"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.2}]},
        )

    model = GatewayReranker("http://gw/", "k", MODEL, timeout=1, transport=httpx.MockTransport(answer))
    assert await model.scores("q" * 900, ["a", "b" * 9000]) == [0.2, 0.9]
    assert (seen["path"], seen["model"], seen["top_n"]) == ("/v1/rerank", MODEL, 2)
    assert (len(seen["query"]), len(seen["documents"][1])) == (400, 800), "within 512 tokens"


@pytest.mark.parametrize(
    "body", [{}, [], {"results": [{"index": 0, "relevance_score": 1.0}]}, {"results": None}]
)
async def test_an_answer_that_does_not_score_every_passage_is_refused(body: Any) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    with pytest.raises(ValueError, match="scored"):
        await GatewayReranker("http://gw", "k", MODEL, timeout=1, transport=transport).scores("q", ["a", "b"])


def test_a_reranking_model_the_gateway_lists_is_never_an_agent_s() -> None:
    from tranibor_api.services.model_catalogue import usages_of
    from tranibor_core.domain import GatewayModel

    fields = {"model_name": MODEL, "litellm_model": "x/rerank"}
    assert usages_of(GatewayModel(**fields, mode="rerank")) == ("rerank",)
    assert usages_of(GatewayModel(**fields, mode="chat")) == ("agent",)
