"""Serving mode `index` (S33-03, ADR 0051): contextual chunks, hybrid search, citations, recall@5."""

from __future__ import annotations

import os
from typing import Any

import pytest
from httpx import AsyncClient

from . import knowledge_fixtures as fx
from .conftest import SUITE_ON_POSTGRES, without_postgres

BASE = "/api/v1/orgs/northwind/knowledge"
#: How the index ranks on the database the suite runs on: in the process on SQLite; on PostgreSQL,
#: hybrid when pgvector is there (required where the image carries it), full-text otherwise.
MODES = (
    {"in-process"}
    if not SUITE_ON_POSTGRES
    else {"hybrid"}
    if os.environ.get("TRANIBOR_TEST_EXPECT_PGVECTOR") == "1"
    else {"hybrid", "full-text"}
)

#: A small framework, one document per format, and the eval set that goes with it.
CORPUS: list[tuple[str, bytes]] = []
EVAL_SET = [
    {"question": "Which TLS version is required for data in transit?", "expected": ["encryption.docx"]},
    {"question": "Does every network zone need its own firewall?", "expected": ["zoning.pptx"]},
    {"question": "How long are application logs retained?", "expected": ["retention.pdf"]},
    {"question": "Who owns the backup of the billing database?", "expected": ["owners.xlsx"]},
    {"question": "What do we do when a certificate expires in production?", "expected": ["runbook.md"]},
]


def corpus() -> list[tuple[str, bytes]]:
    if not CORPUS:
        CORPUS.extend(
            [
                (
                    "encryption.docx",
                    fx.docx(
                        [
                            (1, "Encryption standard", ""),
                            (
                                2,
                                "In transit",
                                "TLS 1.3 is required for every connection; TLS 1.2 is refused.",
                            ),
                            (2, "At rest", "Disks are encrypted with keys held in the vault."),
                        ]
                    ),
                ),
                (
                    "zoning.pptx",
                    fx.pptx(
                        [
                            (
                                "Network zoning principles",
                                "Every zone has its own firewall and a single owner",
                            ),
                            ("DMZ", "Only reverse proxies live in the DMZ"),
                        ]
                    ),
                ),
                ("retention.pdf", fx.pdf(["Log retention policy", "Application logs are retained 90 days"])),
                (
                    "owners.xlsx",
                    fx.xlsx({"Owners": [["system", "backup owner"], ["billing database", "dba team"]]}),
                ),
                (
                    "runbook.md",
                    b"# Incident runbook\n\n## Certificate expired in production\n\n"
                    b"Renew it with the ACME client, then restart the ingress.\n",
                ),
            ]
        )
    return CORPUS


async def _indexed_base(client: AsyncClient, slug: str = "framework", **fields: Any) -> dict[str, Any]:
    from tranibor_api.knowledge.conversion import conversions

    created = await client.post(
        BASE, json={"slug": slug, "name": "Framework", "serving_mode": "index", **fields}
    )
    assert created.status_code == 201, created.text
    for name, data in corpus():
        sent = await client.post(f"{BASE}/{slug}/documents", files={"file": (name, data)})
        assert sent.status_code == 202, sent.text
    await conversions.drain()
    return dict((await client.get(f"{BASE}/{slug}")).json())


# ───────────────────────────── units ─────────────────────────────


def test_a_chunk_carries_its_document_title_and_heading_path() -> None:
    from tranibor_api.knowledge.chunking import chunk

    markdown = (
        "<!-- Slide number: 1 -->\n# Encryption standard\n\nintro\n\n## In transit\n\nTLS 1.3.\n\n"
        "### Exceptions\n\nnone\n\n## At rest\n\n"
        + "\n\n".join(f"paragraph {i} " + "x" * 300 for i in range(6))
    )
    chunks = chunk(markdown, "Encryption standard")
    paths = [c.heading_path for c in chunks]
    assert paths[:3] == [
        ["Encryption standard"],
        ["Encryption standard", "In transit"],
        ["Encryption standard", "In transit", "Exceptions"],
    ]
    assert chunks[1].text == "Encryption standard > In transit\n\nTLS 1.3."
    at_rest = [c for c in chunks if c.heading_path[-1] == "At rest"]
    assert len(at_rest) > 1 and all(len(c.body) <= 1200 for c in at_rest), "a long section is cut"
    assert not any("Slide number" in c.text for c in chunks)


def test_a_chunk_names_its_file_unless_its_title_already_does() -> None:
    """S88-17: the prefix names the document's file, so a passage says where it comes from."""
    from tranibor_api.knowledge.chunking import chunk

    markdown = "# Encryption standard\n\n## In transit\n\nTLS 1.3.\n"
    (in_transit,) = chunk(markdown, "Encryption standard", filename="encryption.docx")
    assert in_transit.text == "encryption.docx: Encryption standard > In transit\n\nTLS 1.3."
    (named,) = chunk("# deploy/values.yaml\n\nreplicas: 3\n", "deploy/values.yaml", filename="values.yaml")
    assert named.text == "deploy/values.yaml\n\nreplicas: 3"


def test_every_chunk_of_a_long_sheet_starts_with_its_header_row() -> None:
    """S88-17: a table longer than a chunk is cut by rows, and each piece repeats the header and its
    separator: rows of figures without their column names say nothing. 2 000 rows: the header and 1 999."""
    from tranibor_api.knowledge.chunking import chunk
    from tranibor_api.knowledge.conversion import title_of
    from tranibor_api.knowledge.convert import convert

    rows: list[list[object]] = [["country", "rate", "code"]] + [
        [f"Country{i}", 0.2, 1000 + i] for i in range(1999)
    ]
    markdown, declared, _, _ = convert(fx.xlsx({"Sheet": rows}), ".xlsx", 2000)
    title = title_of(markdown, declared, "tva-2025.xlsx")
    assert title == "tva-2025"
    chunks = chunk(markdown, title, filename="tva-2025.xlsx")
    prefix = "tva-2025.xlsx: tva-2025 > Sheet\n\n| country | rate | code |\n| --- | --- | --- |\n| Country"
    assert len(chunks) > 10
    for piece in chunks:
        assert piece.text.startswith(prefix), piece.text[:200]
        assert len(piece.body) <= 1200
    shown = [line for c in chunks for line in c.body.splitlines()[2:]]
    assert shown == [f"| Country{i} | 0.2 | {1000 + i} |" for i in range(1999)], "every row once, in order"


def test_a_table_cut_inside_a_paragraph_keeps_its_header_and_what_surrounds_it() -> None:
    """The table's header is found where the table starts; the lines before and after it stay text."""
    from tranibor_api.knowledge.chunking import chunk

    table = "\n".join(["| a | b |", "|:---|---:|", *(f"| {i} | {'x' * 40} |" for i in range(40))])
    markdown = f"# Doc\n\nRates in force:\n{table}\nSource: the ministry.\n"
    chunks = chunk(markdown, "Doc", limit=400)
    bodies = [c.body for c in chunks]
    assert bodies[0].startswith("Rates in force:\n\n| a | b |\n|:---|---:|\n| 0 |")
    assert all(b.startswith("| a | b |\n|:---|---:|\n| ") for b in bodies[1:]), bodies
    assert bodies[-1].endswith("\nSource: the ministry.")


def test_a_distillation_piece_of_a_long_table_keeps_its_header() -> None:
    """The distillation cuts a long section with the chunker's packing: its pieces repeat the header too."""
    from tranibor_api.knowledge.distill import Source, cut_document

    table = "\n".join(["| country | rate |", "| --- | --- |", *(f"| Country{i} | 0.2 |" for i in range(400))])
    pieces = cut_document(Source("tva-2025.xlsx", "tva-2025", "sha256:x", f"## Sheet\n\n{table}\n"), 2000)
    assert len(pieces) > 2
    assert all("| country | rate |\n| --- | --- |\n| Country" in p.markdown for p in pieces)


def test_a_fenced_file_keeps_its_comments_as_code_and_every_chunk_reads_as_code() -> None:
    """S51-05: a YAML `# comment` is not a heading, and a long file is cut into fenced pieces."""
    from tranibor_api.knowledge.chunking import chunk
    from tranibor_api.knowledge.convert import fenced

    yaml = "".join(f"# service {i}\nservice_{i}:\n  replicas: {i}\n\n" for i in range(60))
    chunks = chunk(f"# deploy/values.yaml\n\n{fenced(yaml, 'yaml')}", "deploy/values.yaml", limit=300)
    assert len(chunks) > 1, "a long file is cut"
    assert all(c.heading_path == ["deploy/values.yaml"] for c in chunks), "a comment is no heading"
    for piece in chunks:
        assert piece.body.startswith("```yaml\n") and piece.body.endswith("\n```"), piece.body
        assert len(piece.body) <= 300
    inner = "\n".join(c.body.removeprefix("```yaml\n").removesuffix("\n```") for c in chunks)
    assert [line for line in inner.splitlines() if line] == [line for line in yaml.splitlines() if line]


def test_a_fence_is_longer_than_any_backticks_it_holds() -> None:
    from tranibor_api.knowledge.convert import fenced

    assert fenced('\ufeff{"md": "````"}\r\n', "json") == '`````json\n{"md": "````"}\n`````\n'


def test_reciprocal_rank_fusion_rewards_agreement() -> None:
    from tranibor_api.knowledge.index import bm25, fuse

    assert [key for key, _ in fuse(["a", "b", "c"], ["b", "c", "d"])][:2] == ["b", "c"]
    ranked = bm25("tls version", {"1": "TLS 1.3 everywhere, tls only", "2": "disks at rest", "3": "tls"})
    assert ranked[0] in {"1", "3"} and "2" not in ranked


def test_the_first_of_each_ranking_keeps_a_seat() -> None:
    from tranibor_api.knowledge.index import best_of, fuse

    # The two rankings agree on six chunks; `answer` is first by meaning and shares no word with the question.
    words = [f"c{n}" for n in range(6)]
    meaning = ["answer", *words]
    assert "answer" not in [key for key, _ in fuse(words, meaning)[:5]]

    best = best_of(words, meaning, k=5)
    assert [key for key, _ in best] == ["c0", "c1", "c2", "c3", "answer"]
    assert [score for _, score in best] == sorted((score for _, score in best), reverse=True)
    # Two firsts, each absent from the other ranking, both have a seat and neither takes the other's.
    both = [key for key, _ in best_of(["w", *words], meaning, k=3)]
    assert len(both) == 3 and {"w", "answer"} <= set(both)
    # One ranking, or a first already in: the fusion as it was. Under three seats, too.
    assert best_of(words, k=5) == fuse(words)[:5]
    assert best_of(words, words, k=5) == fuse(words, words)[:5]
    assert best_of(words, meaning, k=2) == fuse(words, meaning)[:2]
    assert best_of([], [], k=5) == []


def test_a_document_takes_one_seat_while_others_wait() -> None:
    from tranibor_api.knowledge.index import best_of, fuse

    # `a` repeats itself in the four best chunks; `d` answers and is sixth.
    ranking = ["a1", "a2", "a3", "a4", "b1", "d1", "c1"]
    owner = {key: key[0] for key in ranking}
    assert "d1" not in [key for key, _ in fuse(ranking, ranking)[:5]]
    best = best_of(ranking, ranking, k=4, documents=owner)
    assert [key for key, _ in best] == ["a1", "b1", "d1", "c1"]
    # Fewer documents than seats: the second passages come back, and the answers stay in the fusion's order.
    best = best_of(ranking, ranking, k=6, documents=owner)
    assert [key for key, _ in best] == ["a1", "a2", "a3", "b1", "d1", "c1"]
    # One document only (a discussion's file): the fusion as it was.
    alone = ["a1", "a2", "a3"]
    assert best_of(alone, alone, k=2, documents=owner) == fuse(alone, alone)[:2]
    # The first by meaning takes no second seat when its document already has one.
    words = ["a1", "b1", "c1", "e1", "f1", "a9"]
    seated = best_of(words, ["a9", *words[1:5], "a1"], k=4, documents={k: k[0] for k in words})
    assert len({key[0] for key, _ in seated}) == 4


async def test_a_search_answers_the_chunk_whose_meaning_is_first_and_words_are_none(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A question in another language than its answer: the words lead elsewhere, the meaning does not."""
    from tranibor_api.knowledge import index
    from tranibor_api.knowledge.embeddings import FakeEmbedder

    await _indexed_base(client)
    question = "firewall logs billing certificate"

    class Bilingual(FakeEmbedder):
        async def embed(self, texts: list[str]) -> list[list[float]]:
            # First by meaning, by far; the chunks the words lead to are near enough to be in both rankings.
            meant = "TLS 1.3 is required in transit " * 3 + question
            return [self._one(meant if t == question else t) for t in texts]

    monkeypatch.setattr(index, "get_embedder", Bilingual)

    async def answered() -> list[str]:
        body = {"query": question, "k": 3}
        hits = (await client.post(f"{BASE}/framework/search", json=body)).json()["hits"]
        assert len(hits) == 3
        return [hit["filename"] for hit in hits]

    seated = await answered()
    assert seated[-1] == "encryption.docx"
    monkeypatch.setattr(index, "best_of", lambda *rankings, k, documents: index.fuse(*rankings)[:k])
    fused = await answered()
    assert "encryption.docx" not in fused, "without its seat, the answer is behind chunks that share a word"
    assert seated[:2] == fused[:2], "the first two are the fusion's"


async def test_the_fake_embedder_is_deterministic() -> None:
    from tranibor_api.knowledge.embeddings import FakeEmbedder, cosine

    one, two, other = await FakeEmbedder().embed(["TLS 1.3 in transit", "TLS 1.3 in transit", "backup owner"])
    assert one == two
    assert cosine(one, two) == pytest.approx(1.0) and cosine(one, other) < 0.5


async def test_the_gateway_embedder_tries_a_timed_out_batch_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """A slow answer from the gateway (seen in production: a reindex lost to one `ReadTimeout`)."""
    import httpx
    from tranibor_api.knowledge.embeddings import GatewayEmbedder

    calls: list[int] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.5, 0.5]}]})

    monkeypatch.setattr(GatewayEmbedder, "RETRY_DELAYS", (0.0, 0.0))
    embedder = GatewayEmbedder("http://gateway", "key", "embed", transport=httpx.MockTransport(answer))
    assert await embedder.embed(["one"]) == [[0.5, 0.5]]
    assert len(calls) == 2


async def test_the_gateway_embedder_does_not_retry_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 422 (a budget exceeded, a refused key) would only be refused again."""
    import httpx
    from tranibor_api.knowledge.embeddings import GatewayEmbedder

    calls: list[int] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(422, json={"error": {"type": "budget_exceeded"}})

    monkeypatch.setattr(GatewayEmbedder, "RETRY_DELAYS", (0.0, 0.0))
    embedder = GatewayEmbedder("http://gateway", "key", "embed", transport=httpx.MockTransport(answer))
    with pytest.raises(httpx.HTTPStatusError):
        await embedder.embed(["one"])
    assert len(calls) == 1


async def test_the_gateway_embedder_does_not_wait_out_a_spent_credit(monkeypatch: pytest.MonkeyPatch) -> None:
    """S63-112: the gateway reports an empty quota as a 429 ("You have no credits remaining").
    Waiting does not refill it: one call, not three, and the error reaches the caller at once."""
    import httpx
    from tranibor_api.knowledge.embeddings import GatewayEmbedder

    calls: list[int] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        body = (
            "litellm.RateLimitError: OpenAIException - Error code: 429 - "
            "You have no credits remaining. Add credits to continue using the API"
        )
        return httpx.Response(429, text=body)

    monkeypatch.setattr(GatewayEmbedder, "RETRY_DELAYS", (0.0, 0.0))
    embedder = GatewayEmbedder("http://gateway", "key", "embed", transport=httpx.MockTransport(answer))
    with pytest.raises(httpx.HTTPStatusError):
        await embedder.embed(["one"])
    assert len(calls) == 1


async def test_the_gateway_embedder_retries_an_azure_rate_limit_that_names_the_quota_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An ordinary Azure OpenAI 429 carries the quota-increase URL: it is a rate limit, not a spent credit."""
    import httpx
    from tranibor_api.knowledge.embeddings import GatewayEmbedder

    calls: list[int] = []
    body = (
        "litellm.RateLimitError: AzureException - Requests to the Embeddings_Create Operation have "
        "exceeded call rate limit of your current OpenAI S0 pricing tier. Please retry after 1 second. "
        "To increase your default rate limit, visit: https://aka.ms/oai/quotaincrease"
    )

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, text=body)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.5, 0.5]}]})

    monkeypatch.setattr(GatewayEmbedder, "RETRY_DELAYS", (0.0, 0.0))
    embedder = GatewayEmbedder("http://gateway", "key", "embed", transport=httpx.MockTransport(answer))
    assert await embedder.embed(["one"]) == [[0.5, 0.5]]
    assert len(calls) == 2


async def test_the_gateway_embedder_does_not_retry_a_spent_litellm_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx
    from tranibor_api.knowledge.embeddings import GatewayEmbedder

    calls: list[int] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, text="Budget has been exceeded! Current cost: 5.0, Max budget: 5.0")

    monkeypatch.setattr(GatewayEmbedder, "RETRY_DELAYS", (0.0, 0.0))
    embedder = GatewayEmbedder("http://gateway", "key", "embed", transport=httpx.MockTransport(answer))
    with pytest.raises(httpx.HTTPStatusError):
        await embedder.embed(["one"])
    assert len(calls) == 1


async def test_the_gateway_embedder_still_retries_a_real_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx
    from tranibor_api.knowledge.embeddings import GatewayEmbedder

    calls: list[int] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, text="Rate limit reached, retry in 1s")
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.5, 0.5]}]})

    monkeypatch.setattr(GatewayEmbedder, "RETRY_DELAYS", (0.0, 0.0))
    embedder = GatewayEmbedder("http://gateway", "key", "embed", transport=httpx.MockTransport(answer))
    assert await embedder.embed(["one"]) == [[0.5, 0.5]]
    assert len(calls) == 2


# ───────────────────────────── the API ─────────────────────────────


async def test_a_search_answers_citations(client: AsyncClient, admin: str) -> None:
    base = await _indexed_base(client)
    assert base["index"]["documents"] == 5, base
    found = await client.post(f"{BASE}/framework/search", json={"query": "Which TLS version in transit?"})
    assert found.status_code == 200, found.text
    result = found.json()
    assert result["mode"] in MODES, "the answer says how it ranked"
    top = result["hits"][0]
    assert (top["filename"], top["heading_path"]) == (
        "encryption.docx",
        ["Encryption standard", "In transit"],
    )
    assert "TLS 1.3 is required" in top["excerpt"]
    assert top["document"] == "Encryption standard" and top["knowledge_base"] == "framework"


async def test_a_search_whose_embedding_the_gateway_refuses_ranks_by_words(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gateway refused a query's embedding (422, seen in production): the search answers anyway,
    ranked by its words, instead of a 500 that leaves the run's agent without its sources."""
    import httpx
    from tranibor_api.knowledge import index

    await _indexed_base(client)

    class Refusing:
        dimensions = 64

        async def embed(self, texts: list[str]) -> list[list[float]]:
            request = httpx.Request("POST", "http://litellm:4000/v1/embeddings")
            raise httpx.HTTPStatusError("422", request=request, response=httpx.Response(422, request=request))

    monkeypatch.setattr(index, "get_embedder", lambda *a, **k: Refusing())
    found = await client.post(f"{BASE}/framework/search", json={"query": "Which TLS version in transit?"})
    assert found.status_code == 200, found.text
    assert found.json()["hits"][0]["filename"] == "encryption.docx"


async def test_a_search_whose_embedding_never_answers_ranks_by_words_at_the_deadline(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S63-112: a gateway that holds the query's embedding (retries on a 429, a slow upstream) must not
    hold the search: it gives up at `QUERY_DEADLINE` and ranks by words."""
    import asyncio

    from tranibor_api.knowledge import index

    await _indexed_base(client)

    class Never:
        dimensions = 64

        async def embed(self, texts: list[str]) -> list[list[float]]:
            await asyncio.sleep(3600)
            raise AssertionError("unreachable")

    monkeypatch.setattr(index, "get_embedder", lambda *a, **k: Never())
    monkeypatch.setattr(index, "QUERY_DEADLINE", 0.2)
    # Only has to stay far below the 3600 s the fake sleeps: a loaded runner takes more than 5 s to answer.
    async with asyncio.timeout(60):
        found = await client.post(f"{BASE}/framework/search", json={"query": "Which TLS version in transit?"})
    assert found.status_code == 200, found.text
    assert found.json()["hits"][0]["filename"] == "encryption.docx"


async def test_a_reindex_keeps_every_document_it_can_embed(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One document the gateway cannot embed leaves only that document out, not the whole base."""
    import httpx
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge import index

    base = await _indexed_base(client)
    real = index.index_document
    failing: list[str] = []

    async def index_document(org: str, document_id: str, embedder: object = None) -> int:
        if not failing:
            failing.append(document_id)
            raise httpx.ReadTimeout("slow")
        return await real(org, document_id)

    monkeypatch.setattr(index, "index_document", index_document)
    async with session_scope() as session:
        base_id = (
            await session.execute(select(KnowledgeBase.id).where(KnowledgeBase.slug == base["slug"]))
        ).scalar_one()
    assert await index.reindex_base("northwind", base_id) > 0
    rebuilt = (await client.get(f"{BASE}/framework")).json()
    assert rebuilt["index"]["documents"] == 4, rebuilt["index"]


async def test_recall_at_5_on_the_eval_set_is_reported(client: AsyncClient, admin: str) -> None:
    """The acceptance of S33-03."""
    await _indexed_base(client)
    put = await client.put(f"{BASE}/framework/eval", json={"cases": EVAL_SET})
    assert put.status_code == 200, put.text
    ran = await client.post(f"{BASE}/framework/eval/run")
    assert ran.status_code == 200, ran.text
    result = ran.json()["eval_result"]
    assert result["k"] == 5 and result["mode"] in MODES
    assert result["recall"] == 1.0, result["cases"]
    assert (await client.get(f"{BASE}/framework")).json()["eval_result"]["recall"] == 1.0, "kept for the page"


async def test_the_eval_measures_the_first_hit_and_the_section_that_answers(
    client: AsyncClient, admin: str
) -> None:
    """Recall@5 says the right document is somewhere in five passages; hit@1 says whether the first one
    is it, and section recall whether the passage found is the part of the document that answers."""
    await _indexed_base(client)
    cases = [
        {**EVAL_SET[0], "section": "Encryption standard > In transit"},
        {**EVAL_SET[4], "section": "certificate EXPIRED in production"},
        {**EVAL_SET[1], "section": "Key rotation"},  # no such section: not found, and said
        EVAL_SET[2],  # names no section: not counted in the section recall
    ]
    assert (await client.put(f"{BASE}/framework/eval", json={"cases": cases})).status_code == 200
    stored = (await client.get(f"{BASE}/framework")).json()["eval_set"]
    assert stored[0]["section"] == "Encryption standard > In transit" and stored[3]["section"] is None
    result = (await client.post(f"{BASE}/framework/eval/run")).json()["eval_result"]
    assert result["section_recall"] == round(2 / 3, 4), result["cases"]
    assert [c["section_found"] for c in result["cases"]] == [True, True, False, None]
    assert result["hit_at_1"] == sum(c["first"] in c["expected"] for c in result["cases"]) / 4
    assert result["hit_at_1"] >= 0.75, result["cases"]
    assert result["cases"][0]["first"] == "encryption.docx"


async def test_an_eval_set_naming_a_shared_title_or_no_document_is_refused(
    client: AsyncClient, admin: str
) -> None:
    """S88-21: an expected name designates one document, by its file name or by a title only it bears."""
    from tranibor_api.knowledge.conversion import conversions

    created = await client.post(BASE, json={"slug": "twins", "name": "Twins", "serving_mode": "index"})
    assert created.status_code == 201, created.text
    for name, rule in (
        ("a.md", "Passwords rotate every 90 days."),
        ("b.md", "Badges are worn at all times."),
    ):
        data = f"# Security policy\n\n{rule}\n".encode()
        assert (await client.post(f"{BASE}/twins/documents", files={"file": (name, data)})).status_code == 202
    await conversions.drain()
    titles = {d["title"] for d in (await client.get(f"{BASE}/twins/documents")).json()["items"]}
    assert titles == {"Security policy"}, titles

    shared = await client.put(
        f"{BASE}/twins/eval", json={"cases": [{"question": "How often?", "expected": ["Security policy"]}]}
    )
    assert shared.status_code == 422, shared.text
    assert "`Security policy` is the title of 2 documents" in shared.text
    unknown = await client.put(
        f"{BASE}/twins/eval", json={"cases": [{"question": "How often?", "expected": ["c.md", "a.md"]}]}
    )
    assert unknown.status_code == 422 and "`c.md` names no document" in unknown.text, unknown.text
    assert (await client.get(f"{BASE}/twins")).json()["eval_set"] == [], "a refused set is not saved"
    by_file = await client.put(
        f"{BASE}/twins/eval", json={"cases": [{"question": "How often?", "expected": ["a.md"]}]}
    )
    assert by_file.status_code == 200, by_file.text


async def test_the_eval_counts_documents_by_id_not_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """S88-21: one document named by its file name and its title counts once; a hit on another document
    that shares the expected title is neither found nor a right first hit."""
    from types import SimpleNamespace

    from tranibor_api.knowledge import index
    from tranibor_api.knowledge.index import Hit, SearchResult

    documents = [
        ("d1", "a.md", "Security policy"),
        ("d2", "b.md", "Security policy"),
        ("d3", "c.md", "Runbook"),
    ]
    hits = [
        Hit("kb", "d2", "Security policy", "b.md", ["Security policy"], "", 1.0),
        Hit("kb", "d3", "Runbook", "c.md", ["Runbook", "Renewal"], "", 0.5),
    ]

    async def named_documents(session: Any, base_id: str) -> list[tuple[str, str, str]]:
        return documents

    async def search(session: Any, bases: Any, query: str, k: int = 5, **_: Any) -> SearchResult:
        return SearchResult(mode="in-process", hits=hits)

    monkeypatch.setattr(index, "named_documents", named_documents)
    monkeypatch.setattr(index, "search", search)
    base = SimpleNamespace(
        id="kb",
        eval_set=[
            {"question": "Passwords?", "expected": ["Security policy"], "section": "Security policy"},
            {"question": "Certificates?", "expected": ["c.md", "Runbook", "a.md"]},
        ],
    )
    result = await index.evaluate(None, base)  # type: ignore[arg-type]
    shared, twice = result["cases"]
    assert shared["unresolved"] == ["Security policy"] and shared["found"] == []
    assert shared["section_found"] is False, "a hit on the other document of that title is not the section"
    assert twice["found"] == ["c.md", "Runbook"] and twice["unresolved"] == []
    assert result["recall"] == round(1 / 3, 4), "c.md once, a.md missing, the shared title missing"
    assert result["hit_at_1"] == 0.0, "the first hit is b.md, not the document the title was meant for"


def test_a_hit_is_in_a_section_when_its_headings_run_through_it() -> None:
    from tranibor_api.knowledge.index import in_section

    path = ["Security policy", "Encryption", "In transit"]
    assert in_section(path, "Encryption > In transit")
    assert in_section(path, "in  TRANSIT")
    assert in_section(path, "Encryption"), "a chunk of a subsection is in its parent section"
    assert not in_section(path, "In transit > Encryption")
    assert not in_section(path, "At rest")
    assert not in_section(path, " > ")
    assert not in_section([], "Encryption")


async def test_a_files_base_switched_to_index_is_indexed(client: AsyncClient, admin: str) -> None:
    from tranibor_api.knowledge.conversion import conversions

    await _indexed_base(client, "framework", serving_mode="files")
    assert (await client.get(f"{BASE}/framework")).json()["index"] is None
    assert (await client.post(f"{BASE}/framework/search", json={"query": "TLS"})).status_code == 409
    await client.patch(f"{BASE}/framework", json={"serving_mode": "index"})
    await conversions.drain()
    assert (await client.get(f"{BASE}/framework")).json()["index"]["documents"] == 5
    again = await client.post(f"{BASE}/framework/reindex")
    assert again.status_code == 202
    await conversions.drain()
    assert (await client.get(f"{BASE}/framework")).json()["index"]["documents"] == 5


async def test_a_deleted_document_leaves_the_index(client: AsyncClient, admin: str) -> None:
    base = await _indexed_base(client)
    encryption = next(d for d in base["documents"] if d["filename"] == "encryption.docx")
    await client.delete(f"{BASE}/framework/documents/{encryption['id']}")
    found = (await client.post(f"{BASE}/framework/search", json={"query": "TLS 1.3 in transit"})).json()
    assert "encryption.docx" not in {hit["filename"] for hit in found["hits"]}


async def test_a_run_searches_only_the_bases_it_is_served(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """The sidecar's `knowledge_search`: the run's `index` bases, while served to its project."""
    from sqlalchemy import select
    from tranibor_api.db.models import Event, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    await _indexed_base(client, "framework")
    await _indexed_base(client, "other-team", scope="projects", projects=["billing-api"])
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key="BILLING-9", title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(
            Run(
                id="run-search",
                work_item_id=item.id,
                project_id=project["id"],
                stage_role="implement",
                status="running",
                stage_input={"knowledge": [{"slug": "framework", "mode": "index"}]},
            )
        )
    token = mint_run_token(
        "run-search", project_slug="billing-api", work_item_key="BILLING-9", ttl_minutes=30
    )
    headers = {"Authorization": f"Bearer {token}"}

    async def bases_found(query: str) -> set[str]:
        answer = await client.post(
            "/api/v1/internal/runs/run-search/knowledge/search", json={"query": query}, headers=headers
        )
        assert answer.status_code == 200, answer.text
        return {hit["knowledge_base"] for hit in answer.json()["hits"]}

    assert await bases_found("TLS version in transit") == {"framework"}, (
        "not `other-team`: the run does not name it"
    )
    # What the run was shown is kept, for the grounding guard (ADR 0257 section 7, S91-26).
    async with session_scope() as session:
        kept = (
            (await session.execute(select(Event).where(Event.type == "tranibor.run.knowledge_passages")))
            .scalars()
            .all()
        )
    assert kept and all(e.subject == "run-search" and e.payload["passages"] for e in kept)
    await client.patch(f"{BASE}/framework", json={"scope": "projects", "projects": ["billing-api"]})
    assert await bases_found("TLS") == {"framework"}
    await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "web", "name": "Web", "config": {"slug": "web", "org": "northwind"}},
    )
    await client.patch(f"{BASE}/framework", json={"projects": ["web"]})
    assert await bases_found("TLS") == set(), "a base no longer served to the project answers nothing"


async def test_a_run_reads_a_cited_document_by_section_and_only_from_its_bases(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """The sidecar's `knowledge_read` (ADR 0051 decision 33): the section a search hit cites, read whole,
    from the run's `index` bases only, while they are served to its project."""
    from tranibor_api.db.models import KnowledgeDocument, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.reading import READ_CHARS
    from tranibor_api.security import mint_run_token

    await _indexed_base(client, "framework")
    other = await _indexed_base(client, "other-team", scope="projects", projects=["billing-api"])
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key="BILLING-9", title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(
            Run(
                id="run-read", work_item_id=item.id, project_id=project["id"], stage_role="implement",
                status="running", stage_input={"knowledge": [{"slug": "framework", "mode": "index"}]},
            )
        )  # fmt: skip
    headers = {
        "Authorization": "Bearer "
        + mint_run_token("run-read", project_slug="billing-api", work_item_key="BILLING-9", ttl_minutes=30)
    }
    route = "/api/v1/internal/runs/run-read/knowledge"
    found = await client.post(f"{route}/search", json={"query": "TLS version in transit"}, headers=headers)
    hit = next(h for h in found.json()["hits"] if h["filename"] == "encryption.docx")

    async def read(**body: Any) -> Any:
        return await client.post(
            f"{route}/read", json={"knowledge_base": "framework", **body}, headers=headers
        )

    section = await read(document_id=hit["document_id"], section=" > ".join(hit["heading_path"]))
    assert section.status_code == 200, section.text
    answer = section.json()
    assert answer["found"] and answer["section"] == "1.1" and answer["filename"] == "encryption.docx"
    assert answer["heading_path"] == ["Encryption standard", "In transit"] and not answer["cut"]
    assert "TLS 1.3 is required" in answer["text"] and "vault" not in answer["text"], "that section only"
    assert answer["version"]

    whole = (await read(document_id=hit["document_id"])).json()
    assert whole["section"] is None and "vault" in whole["text"] and "TLS 1.3" in whole["text"]

    missing = (await read(document_id=hit["document_id"], section="Key rotation")).json()
    assert not missing["found"] and missing["text"] == ""
    assert "1.1 In transit" in missing["outline"] and "1.2 At rest" in missing["outline"]

    async with session_scope() as session:
        document = await session.get(KnowledgeDocument, hit["document_id"])
        assert document is not None
        document.markdown = "# Long\n\n## Part one\n\n" + "x " * READ_CHARS + "\n\n## Part two\n\nend\n"
    cut = (await read(document_id=hit["document_id"])).json()
    assert cut["cut"] and len(cut["text"]) == READ_CHARS and cut["characters"] > READ_CHARS
    assert "1.1 Part one" in cut["outline"] and "1.2 Part two" in cut["outline"]

    # Read as it is served (ADR 0174): with its OKF header, whose `# comment` is no section.
    async with session_scope() as session:
        document = await session.get(KnowledgeDocument, hit["document_id"])
        assert document is not None
        document.markdown = "---\ntype: Policy\n# reviewed yearly\n---\n# Policy\n\n## Scope\n\nAll.\n"
    served = (await read(document_id=hit["document_id"])).json()
    assert served["text"].startswith("---\n") and "type: Policy" in served["text"]
    scope = (await read(document_id=hit["document_id"], section="1.1")).json()
    assert scope["heading_path"] == ["Policy", "Scope"] and scope["text"].startswith("## Scope")
    # A document that declares itself withdrawn is not read, as it is neither served nor indexed.
    async with session_scope() as session:
        document = await session.get(KnowledgeDocument, hit["document_id"])
        assert document is not None
        document.markdown = "---\nstatus: deprecated\n---\n# Policy\n"
    assert (await read(document_id=hit["document_id"])).status_code == 404

    # A base the run does not name, a document of another base, an unknown document: the same 404.
    other_document = other["documents"][0]["id"]
    assert (await read(document_id=other_document)).status_code == 404
    elsewhere = await client.post(
        f"{route}/read", json={"knowledge_base": "other-team", "document_id": other_document}, headers=headers
    )
    assert elsewhere.status_code == 404
    assert (await read(document_id="nope")).status_code == 404
    await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "web", "name": "Web", "config": {"slug": "web", "org": "northwind"}},
    )
    await client.patch(f"{BASE}/framework", json={"scope": "projects", "projects": ["web"]})
    assert (await read(document_id=hit["document_id"])).status_code == 404, "no longer served: not read"


# ───────────────────────────── PostgreSQL ─────────────────────────────


@without_postgres
async def test_postgres_ranks_hybrid_with_pgvector_and_full_text_without(pg_app: Any) -> None:
    """With pgvector the mode is `hybrid`; without it (the migration could not create the extension),
    `full-text` — and both find the right passage. Which one runs depends on the database given."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import has_vector_column, index_document, search

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        session.add(org)
        await session.flush()
        base = KnowledgeBase(
            org_id=org.id, slug="kb", name="KB", scope="org", projects=[], groups=[], serving_mode="index"
        )
        session.add(base)
        await session.flush()
        ids = []
        for name, markdown in (
            ("encryption.docx", "# Encryption standard\n\n## In transit\n\nTLS 1.3 is required.\n"),
            ("zoning.pptx", "# Network zoning\n\nEvery zone has a firewall.\n"),
        ):
            document = KnowledgeDocument(
                org_id=org.id, knowledge_base_id=base.id, filename=name, title=name, mime="x",
                size_bytes=1, digest=f"sha256:{name}", markdown=markdown, status="ready",
            )  # fmt: skip
            session.add(document)
            await session.flush()
            ids.append(document.id)
    for document_id in ids:
        assert await index_document("a", document_id) > 0
    async with session_scope(orgs=["a"]) as session:
        vector = await has_vector_column(session)
        base = (await session.execute(select(KnowledgeBase))).scalar_one()
        result = await search(session, [base], "which TLS version in transit")
    assert result.mode == ("hybrid" if vector else "full-text")
    if os.environ.get("TRANIBOR_TEST_EXPECT_PGVECTOR") == "1":
        assert vector, "the database has pgvector: the hybrid ranking must be what ran"
    assert result.hits[0].filename == "encryption.docx"
    assert result.hits[0].heading_path == ["Encryption standard", "In transit"]
    async with session_scope(orgs=["b"]) as session:
        assert (await search(session, [base], "TLS")).hits == [], (
            "another organisation's chunks are invisible"
        )


async def test_the_eval_says_documents_are_still_being_indexed(client: AsyncClient, admin: str) -> None:
    """Indexing is asynchronous: a score taken while a document is still converting is not a verdict."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument
    from tranibor_api.db.session import session_scope

    base = await _indexed_base(client)
    assert (await client.put(f"{BASE}/framework/eval", json={"cases": EVAL_SET})).status_code == 200
    settled = (await client.post(f"{BASE}/framework/eval/run")).json()["eval_result"]
    assert settled["indexing"] == {"in_progress": False, "pending": 0, "converting": 0}
    async with session_scope() as session:
        found = (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == base["slug"]))
        ).scalar_one()
        for status, name in (("pending", "p.md"), ("converting", "c.md")):
            session.add(
                KnowledgeDocument(
                    org_id=found.org_id,
                    knowledge_base_id=found.id,
                    filename=name,
                    title=name,
                    mime="text/markdown",
                    size_bytes=1,
                    digest=f"digest-{name}",
                    status=status,
                )
            )
    waiting = (await client.post(f"{BASE}/framework/eval/run")).json()["eval_result"]
    assert waiting["indexing"] == {"in_progress": True, "pending": 1, "converting": 1}


# ───────────────────────────── S88-19: the excerpt that answers ─────────────────────────────


def test_an_excerpt_holds_the_answer_in_the_second_half_of_its_chunk() -> None:
    from tranibor_api.knowledge.index import EXCERPT, excerpt_of

    filler = " ".join(f"Rule {n} of the operations handbook applies to every team." for n in range(12))
    body = f"{filler}\n\nBackups are encrypted with AES-256 before they leave the site.\n\n{filler}"
    assert len(body) > 2 * EXCERPT and body.index("AES-256") > EXCERPT
    shown = excerpt_of(body, "How are the backups encrypted?")
    assert "Backups are encrypted with AES-256" in shown
    assert len(shown) <= EXCERPT + 2, "the same length budget, give or take the ellipses"
    assert shown.startswith("…") and shown.endswith("…")


def test_an_excerpt_of_a_short_chunk_is_the_chunk_and_with_no_shared_word_its_start() -> None:
    from tranibor_api.knowledge.index import EXCERPT, excerpt_of

    assert excerpt_of("TLS 1.3 everywhere.", "anything") == "TLS 1.3 everywhere."
    body = "x" * (EXCERPT * 2)
    assert excerpt_of(body, "backups") == "x" * (EXCERPT - 1) + "…"


def test_accents_and_case_do_not_hide_the_answer() -> None:
    from tranibor_api.knowledge.index import EXCERPT, excerpt_of

    filler = "Texte sans rapport avec la question posée. " * 30  # lang: fr-ok
    body = f"{filler}Les sauvegardes sont CHIFFRÉES en AES-256.\n{filler}"  # lang: fr-ok
    assert "AES-256" in excerpt_of(body, "sauvegardes chiffrees")  # lang: fr-ok
    assert len(body) > EXCERPT
