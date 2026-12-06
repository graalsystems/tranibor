"""S88-06 (ADR 0246 §2): near duplicates are found by a mechanism, MinHash signatures banded, on the seeded
corpus whose three pairs of near duplicates are known; no other pair of its documents is reported."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from tranibor_testkit.knowledge_seeded import load

BASE = "/api/v1/orgs/northwind/knowledge"


def test_the_seeded_near_duplicates_are_found_and_nothing_else() -> None:
    from tranibor_api.knowledge.minhash import near_duplicates, signature

    corpus = load()
    signed = [(d.file, signature(d.text)) for d in corpus.documents.values()]
    found = {frozenset((a, b)) for a, b, _ in near_duplicates([(k, v) for k, v in signed if v])}
    expected = {frozenset((pair.a, pair.b)) for pair in corpus.near_duplicates}
    assert len(expected) == 3
    assert found == expected


def test_a_signature_is_the_same_everywhere_and_ignores_case_accents_and_the_header() -> None:
    from tranibor_api.knowledge.minhash import PERMUTATIONS, signature, similarity

    text = "Les sauvegardes quotidiennes sont conservées trente jours sur le site secondaire."  # lang: fr-ok
    first = signature(text)
    assert first is not None and len(first) == PERMUTATIONS
    assert signature(text) == first, "deterministic"
    shouted = "---\ntype: Policy\n---\n" + text.upper().replace("É", "E")  # lang: fr-ok
    assert similarity(first, signature(shouted) or []) == 1.0
    assert signature("") is None
    assert signature("Short text.") is not None, "a text shorter than a shingle still has a signature"


def test_unrelated_documents_are_not_paired_even_with_the_threshold_lowered() -> None:
    from tranibor_api.knowledge.minhash import near_duplicates, signature

    a = signature("Every network zone has its own firewall and its rules are reviewed every month by owners.")
    b = signature("Purchase requests above five thousand euros need two quotes and the approval of finance.")
    assert a and b
    assert near_duplicates([("a", a), ("b", b)], threshold=0.3) == []


async def test_the_health_report_names_the_pairs_and_the_unsigned_documents(
    client: AsyncClient, admin: str
) -> None:
    from sqlalchemy import select, update
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.conversion import conversions
    from tranibor_api.knowledge.index import reindex_base

    corpus = load()
    await client.post(BASE, json={"slug": "seeded", "name": "Seeded"})
    for document in corpus.documents.values():
        sent = await client.post(
            f"{BASE}/seeded/documents", files={"file": (document.file, document.text.encode())}
        )
        assert sent.status_code == 202, sent.text
    await conversions.drain()

    def line(health: dict[str, Any], key: str) -> dict[str, Any]:
        return next(item for item in health["lines"] if item["key"] == key)

    health = (await client.get(f"{BASE}/seeded/health")).json()
    twins = line(health, "near_duplicates")
    assert twins["count"] == 3, twins
    assert any("laptop-handover.md ≈ laptop-handover-2026.md" in i["name"] for i in twins["items"])
    assert line(health, "unsigned")["count"] == 0

    # Documents converted before signatures existed are counted apart, and a reindex signs them.
    async with session_scope() as session:
        await session.execute(update(KnowledgeDocument).values(minhash=None))
        base_id = (await session.execute(select(KnowledgeBase.id))).scalar_one()
    health = (await client.get(f"{BASE}/seeded/health")).json()
    assert line(health, "unsigned")["count"] == len(corpus.documents)
    assert line(health, "near_duplicates")["count"] == 0
    await reindex_base("northwind", base_id)
    health = (await client.get(f"{BASE}/seeded/health")).json()
    assert (line(health, "unsigned")["count"], line(health, "near_duplicates")["count"]) == (0, 3)
