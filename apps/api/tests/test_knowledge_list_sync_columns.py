"""The knowledge bases listing carries each base's sources count and latest sync (OR-1204A-knowledge-columns).

The console's `/knowledge` table shows both columns: the listing reads them for its whole page in one
aggregate query, never one query per base.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from httpx import AsyncClient
from sqlalchemy import update

BASE = "/api/v1/orgs/northwind/knowledge"


async def _source(client: AsyncClient, slug: str, name: str) -> str:
    created = await client.post(
        f"{BASE}/{slug}/sources",
        json={"kind": "web", "name": name, "config": {"url": f"https://docs.example.com/{name}"}},
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _synced(source_id: str, at: datetime) -> None:
    from tranibor_api.db.models import KnowledgeSource
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(KnowledgeSource).where(KnowledgeSource.id == source_id).values(last_synced_at=at)
        )


async def test_the_listing_carries_the_sources_count_and_the_latest_sync(
    client: AsyncClient, admin: str
) -> None:
    for slug in ("framework", "handbook", "empty"):
        assert (await client.post(BASE, json={"slug": slug, "name": slug.title()})).status_code == 201
    older = await _source(client, "framework", "older")
    newer = await _source(client, "framework", "newer")
    await _source(client, "framework", "never")
    await _source(client, "handbook", "pending")
    await _synced(older, datetime(2026, 12, 1, 8, 0, tzinfo=UTC))
    await _synced(newer, datetime(2026, 12, 7, 9, 30, tzinfo=UTC))

    listed = await client.get(BASE)
    assert listed.status_code == 200, listed.text
    items: dict[str, dict[str, Any]] = {item["slug"]: item for item in listed.json()["items"]}
    assert items["framework"]["sources_count"] == 3
    # the most recent sync across the sources; a source never synced does not hide it
    assert items["framework"]["last_synced_at"].startswith("2026-12-07T09:30")
    assert items["handbook"]["sources_count"] == 1 and items["handbook"]["last_synced_at"] is None
    assert items["empty"]["sources_count"] == 0 and items["empty"]["last_synced_at"] is None

    # the reading of one base says the same
    one = (await client.get(f"{BASE}/framework")).json()
    assert one["sources_count"] == 3 and one["last_synced_at"].startswith("2026-12-07T09:30")


async def test_the_listing_reads_the_sources_of_its_page_in_one_query(
    client: AsyncClient, admin: str
) -> None:
    from sqlalchemy import event
    from tranibor_api.db.session import get_engine

    for index in range(4):
        slug = f"base-{index}"
        assert (await client.post(BASE, json={"slug": slug, "name": slug})).status_code == 201
        await _source(client, slug, f"site-{index}")
    seen: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        if "knowledge_sources" in statement:
            seen.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        listed = await client.get(BASE)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert listed.status_code == 200, listed.text
    assert [item["sources_count"] for item in listed.json()["items"]] == [1, 1, 1, 1]
    assert len(seen) == 1, f"{len(seen)} queries on the sources for 4 bases: the listing is N+1"
