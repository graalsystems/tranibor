"""A knowledge chunk records the model that computed its vector (#2854).

The search compared a query's vector with every stored vector of the same dimension: after the deployment's
embedding model changed to another of the same dimension, vectors of two models were compared and the ranking
became noise without an error. Now a chunk records `embedding_model`, a search compares only the vectors its
own model computed, ranks the others by their words and says so (`lexical_only`: Ask and the MCP door tell the
model the semantic ranking was unavailable), until the base is reindexed.

Proven through the API on SQLite (in-process ranking), the SQL of the pgvector arm by a recording session, and
the migration's backfill on a real PostgreSQL (`test_migrations_postgres.py`). NOT proven here: the pgvector
arm against a real pgvector (the CI's `python-postgres` job runs this file there, where the vector arm always
answers neighbours, so the API test is skipped)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .conftest import SUITE_ON_POSTGRES

BASE = "/api/v1/orgs/northwind/knowledge"
DOCUMENT = b"# Ledger\n\nCredit notes are posted to the ledger at the end of the month.\n"


async def _indexed(client: AsyncClient) -> None:
    from tranibor_api.knowledge.conversion import conversions

    created = await client.post(BASE, json={"slug": "ledger", "name": "Ledger", "serving_mode": "index"})
    assert created.status_code == 201, created.text
    sent = await client.post(f"{BASE}/ledger/documents", files={"file": ("ledger.md", DOCUMENT)})
    assert sent.status_code == 202, sent.text
    await conversions.drain()


async def _search(query: str) -> Any:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge import index

    async with session_scope(orgs="*") as session:
        base = (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == "ledger"))
        ).scalar_one()
        return await index.search(session, [base], query)


class _AnotherModel:
    """A model of the same dimension as the fake one that answers, for any text, the vector the fake one
    computed for the document: compared with the stored vectors, every query would find the chunk."""

    model = "another/same-dimension"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        from tranibor_api.knowledge.embeddings import FakeEmbedder

        (vector,) = await FakeEmbedder().embed(["Ledger Credit notes are posted to the ledger"])
        return [vector for _ in texts]


@pytest.mark.skipif(SUITE_ON_POSTGRES, reason="the in-process ranking is SQLite's")
async def test_a_vector_of_another_model_is_not_compared_and_the_search_says_so(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeChunk
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge import index
    from tranibor_api.knowledge.embeddings import FakeEmbedder

    await _indexed(client)
    async with session_scope(orgs="*") as session:
        models = set((await session.execute(select(KnowledgeChunk.embedding_model))).scalars())
    assert models == {FakeEmbedder.model}, "each chunk names the model that computed its vector"
    same = await _search("credit notes")
    assert same.hits and not same.lexical_only, "the model that embedded the base: both rankings"

    monkeypatch.setattr(index, "get_embedder", lambda *a, **k: _AnotherModel())
    unrelated = await _search("zebra crossing")
    assert unrelated.hits == [], "no shared word: a vector of the former model must not make it a hit"
    assert unrelated.lexical_only, "and the search says it ranked by words alone"
    words = await _search("credit notes")
    assert [hit.filename for hit in words.hits] == ["ledger.md"] and words.lexical_only


@pytest.mark.skipif(SUITE_ON_POSTGRES, reason="the in-process ranking is SQLite's")
async def test_a_reindex_records_the_new_model_and_compares_its_vectors_again(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge import index
    from tranibor_api.knowledge.embeddings import FakeEmbedder

    await _indexed(client)

    class Renamed(FakeEmbedder):
        model = "fake/renamed"

    monkeypatch.setattr(index, "get_embedder", lambda *a, **k: Renamed())
    assert (await _search("credit notes")).lexical_only
    async with session_scope(orgs="*") as session:
        from sqlalchemy import select

        base = (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == "ledger"))
        ).scalar_one()
        org, base_id = base.org_id, base.id
    await index.reindex_base(org, base_id)
    assert not (await _search("credit notes")).lexical_only, "reindexed: its vectors are the model's again"


@pytest.mark.skipif(SUITE_ON_POSTGRES, reason="the in-process ranking is SQLite's")
async def test_the_base_says_to_reindex_and_the_console_s_search_says_words_alone(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rest of #2854: the base's page (`index.to_reindex`) and the console's search (`lexical_only`) say
    what the search does once the deployment's model changed, and stop saying it once it is reindexed."""
    from tranibor_api.knowledge import index
    from tranibor_api.knowledge.embeddings import FakeEmbedder

    await _indexed(client)

    async def state() -> tuple[bool, bool]:
        base = (await client.get(f"{BASE}/ledger")).json()
        found = await client.post(f"{BASE}/ledger/search", json={"query": "credit notes"})
        assert found.status_code == 200, found.text
        assert found.json()["hits"], "ranked by words, still found"
        return base["index"]["to_reindex"], found.json()["lexical_only"]

    assert await state() == (False, False), "the model that embedded the base"

    class Renamed(FakeEmbedder):
        model = "fake/renamed"

    monkeypatch.setattr(index, "get_embedder", lambda *a, **k: Renamed())
    assert await state() == (True, True), "another model: to reindex, and the search ranked by words"
    assert (await client.post(f"{BASE}/ledger/reindex")).status_code == 202
    await _reindexed()
    assert await state() == (False, False), "reindexed: its vectors are the deployment's model's again"


async def _reindexed() -> None:
    """The reindex the route started in the background, waited for."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge import index

    async with session_scope(orgs="*") as session:
        base = (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == "ledger"))
        ).scalar_one()
        org, base_id = base.org_id, base.id
    await index.reindex_base(org, base_id)


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, statement: Any, arguments: dict[str, Any]) -> list[tuple[str]]:
        self.calls.append((str(statement), dict(arguments)))
        return []


async def test_the_pgvector_arm_compares_only_the_vectors_of_the_query_s_model() -> None:
    from tranibor_api.knowledge import index

    recorder = _Recorder()
    await index._nearest(recorder, ["b1"], [0.1, 0.2], "platform/embed")  # type: ignore[arg-type]
    [(sql, arguments)] = recorder.calls
    assert "embedding_model = :model" in sql and arguments["model"] == "platform/embed"
