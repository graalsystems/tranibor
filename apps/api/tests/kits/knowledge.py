"""What the knowledge base tests share (ADR 0051): a base made, a document uploaded and converted."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

BASE = "/api/v1/orgs/northwind/knowledge"


async def create_base(client: AsyncClient, slug: str = "architecture", **fields: Any) -> dict[str, Any]:
    created = await client.post(BASE, json={"slug": slug, "name": slug.title(), **fields})
    assert created.status_code == 201, created.text
    return dict(created.json())


async def upload(client: AsyncClient, name: str, data: bytes, slug: str = "architecture") -> Any:
    return await client.post(f"{BASE}/{slug}/documents", files={"file": (name, data)})


async def converted(
    client: AsyncClient, name: str, data: bytes, slug: str = "architecture"
) -> dict[str, Any]:
    """Uploads the file, waits for its conversion, and reads the document back with its markdown."""
    from tranibor_api.knowledge.conversion import conversions

    sent = await upload(client, name, data, slug)
    assert sent.status_code == 202, sent.text
    await conversions.drain()
    read = await client.get(f"{BASE}/{slug}/documents/{sent.json()['id']}")
    assert read.status_code == 200, read.text
    return dict(read.json())
