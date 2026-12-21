"""A document the index refuses is not `ready` (#3370).

The organisation's catalogue had the embedding model enabled for the usage `agent` only: `index_in_session`
raised `ModelNotAllowedError` at upload and at reindex, and the document still read `ready`, with no error,
so the base answered nothing without saying why. Now the document is `index_failed` with the reason, the
base's index report says that the model may not embed before any upload, and a reindex after the model is
allowed brings the document back to `ready`.

Proven through the API. NOT proven here: a PostgreSQL without pgvector, which embeds nothing and so has no
model to refuse (the tests skip there)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .kits.model_gateway import Scripted, gateway  # noqa: F401 - the fixture

BASE = "/api/v1/orgs/northwind/knowledge"
MODELS = "/api/v1/orgs/northwind/models"
#: A model nobody priced is not used (S106-09): the entry this test makes carries a price.
PRICE = {"input_per_1k": 0.0001, "output_per_1k": 0.0}


async def _set_usages(client: AsyncClient, usages: list[str]) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.knowledge.embeddings import embedding_model

    name = embedding_model(get_settings())
    entries = (await client.get(MODELS)).json()["entries"]
    entry = next((e for e in entries if e["model_name"] == name), None)
    if entry is None:
        answered = await client.post(
            MODELS, json={"model_name": name, "usages": usages, "price_override": PRICE}
        )
    else:
        answered = await client.patch(
            f"{MODELS}/{entry['id']}", json={"usages": usages, "price_override": PRICE}
        )
    assert answered.status_code < 300, answered.text


async def _skip_without_embedding() -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import FULL_TEXT, search_mode

    async with session_scope(orgs=["northwind"]) as session:
        if await search_mode(session) == FULL_TEXT:
            pytest.skip("full-text mode embeds nothing: no model to refuse")


async def _upload(client: AsyncClient) -> dict[str, Any]:
    from tranibor_api.knowledge.conversion import conversions

    created = await client.post(BASE, json={"slug": "kb", "name": "KB", "serving_mode": "index"})
    assert created.status_code == 201, created.text
    sent = await client.post(
        f"{BASE}/kb/documents", files={"file": ("a.md", b"# A\n\nTLS 1.3 is required.\n")}
    )
    assert sent.status_code == 202, sent.text
    await conversions.drain()
    return (await client.get(f"{BASE}/kb/documents")).json()["items"][0]


async def test_a_document_the_model_cannot_embed_is_index_failed_until_a_reindex(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    from tranibor_api.knowledge.conversion import conversions

    await _skip_without_embedding()
    await _set_usages(client, ["agent"])
    document = await _upload(client)
    assert document["status"] == "index_failed", document
    assert "/admin/models" in document["error"] and "embed" in document["error"]
    listed = (await client.get(f"{BASE}/kb/documents", params={"status": "index_failed"})).json()["items"]
    assert [d["id"] for d in listed] == [document["id"]]
    base = (await client.get(f"{BASE}/kb")).json()
    assert base["documents_by_status"] == {"index_failed": 1}
    assert base["index"]["chunks"] == 0

    await _set_usages(client, ["agent", "embed"])
    assert (await client.post(f"{BASE}/kb/reindex")).status_code == 202
    await conversions.drain()
    again = (await client.get(f"{BASE}/kb/documents")).json()["items"][0]
    assert again["status"] == "ready" and again["error"] is None, again
    assert (await client.get(f"{BASE}/kb")).json()["index"]["chunks"] > 0


async def test_the_base_says_the_embedding_model_is_not_allowed_before_any_upload(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    await _skip_without_embedding()
    created = await client.post(BASE, json={"slug": "kb", "name": "KB", "serving_mode": "index"})
    assert created.status_code == 201, created.text
    assert (await client.get(f"{BASE}/kb")).json()["index"]["embedding_refusal"] is None
    await _set_usages(client, ["agent"])
    refusal = (await client.get(f"{BASE}/kb")).json()["index"]["embedding_refusal"]
    assert refusal and "/admin/models" in refusal and "embed" in refusal


async def test_an_eval_of_a_base_without_passages_says_so(
    client: AsyncClient,
    admin: str,
    gateway: Scripted,  # noqa: F811
) -> None:
    await _skip_without_embedding()
    await _set_usages(client, ["agent"])
    await _upload(client)
    put = await client.put(f"{BASE}/kb/eval", json={"cases": [{"question": "TLS?", "expected": ["a.md"]}]})
    assert put.status_code == 200, put.text
    result = (await client.post(f"{BASE}/kb/eval/run")).json()["eval_result"]
    assert result["passages"] == 0 and result["index_failed"] == 1, result
