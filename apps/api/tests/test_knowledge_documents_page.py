"""A knowledge base's documents, paged and searched by the server (ADR 0206).

The console's document table read every document inline with the base and filtered nothing: a base
of a few hundred documents was one long page, and no document could be found by its name.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .kits.knowledge import BASE
from .kits.knowledge import converted as _converted
from .kits.knowledge import create_base as _base


async def _three(client: AsyncClient) -> list[dict[str, Any]]:
    await _base(client)
    return [
        await _converted(client, name, f"# {title}\n\nBody of {title}.\n".encode())
        for name, title in (
            ("zoning.md", "Network zoning"),
            ("tls.md", "Encryption in transit"),
            ("backup_100%.md", "Backup policy"),
        )
    ]


async def _page(client: AsyncClient, **params: str) -> dict[str, Any]:
    answer = await client.get(f"{BASE}/architecture/documents", params=params)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


async def test_the_documents_come_newest_first_one_page_at_a_time(client: AsyncClient, admin: str) -> None:
    uploaded = await _three(client)
    first = await _page(client, limit="2")
    assert [d["id"] for d in first["items"]] == [uploaded[2]["id"], uploaded[1]["id"]]
    assert first["meta"]["has_more"] is True and first["meta"]["next_cursor"]
    assert all(d["markdown"] is None for d in first["items"])
    second = await _page(client, limit="2", cursor=first["meta"]["next_cursor"])
    assert [d["id"] for d in second["items"]] == [uploaded[0]["id"]]
    assert second["meta"] == {"has_more": False, "next_cursor": None}


async def test_a_document_is_found_by_its_title_or_its_file_name(client: AsyncClient, admin: str) -> None:
    await _three(client)
    by_title = await _page(client, q="ENCRYPTION")
    assert [d["filename"] for d in by_title["items"]] == ["tls.md"]
    by_file = await _page(client, q="zoning.m")
    assert [d["filename"] for d in by_file["items"]] == ["zoning.md"]
    # `%` and `_` are characters, not wildcards
    assert [d["filename"] for d in (await _page(client, q="100%"))["items"]] == ["backup_100%.md"]
    assert (await _page(client, q="_1"))["items"][0]["filename"] == "backup_100%.md"
    assert (await _page(client, q="p_l"))["items"] == []
    assert (await _page(client, q="nothing like it"))["items"] == []


async def test_the_search_reaches_beyond_the_first_page(client: AsyncClient, admin: str) -> None:
    """The oldest document is not on the first page, and the search still finds it."""
    uploaded = await _three(client)
    assert uploaded[0]["id"] not in [d["id"] for d in (await _page(client, limit="1"))["items"]]
    found = await _page(client, q="zoning", limit="1")
    assert [d["id"] for d in found["items"]] == [uploaded[0]["id"]]


async def test_the_status_filter_takes_several_states_and_refuses_an_unknown_one(
    client: AsyncClient, admin: str
) -> None:
    await _three(client)
    assert len((await _page(client, status="ready"))["items"]) == 3
    assert (await _page(client, status="pending,converting"))["items"] == []
    assert (await _page(client, status="failed", q="zoning"))["items"] == []
    refused = await client.get(f"{BASE}/architecture/documents", params={"status": "ready,lost"})
    assert refused.status_code == 422 and "lost" in refused.text


async def test_a_cursor_the_api_did_not_write_is_refused(client: AsyncClient, admin: str) -> None:
    await _three(client)
    refused = await client.get(f"{BASE}/architecture/documents", params={"cursor": "not-a-cursor"})
    assert refused.status_code == 422
