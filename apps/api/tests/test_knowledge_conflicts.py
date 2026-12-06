"""S88-08 (ADR 0246 §7-8): a base's conflict register. A conflict found again is the same row and keeps a
person's decision; the platform closes one only when a quoted sentence is gone; who cannot read the base
does not see its register; who cannot curate it does not decide."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from httpx import AsyncClient

from .conftest import login

BASE = "/api/v1/orgs/northwind/knowledge"
SHORT = b"# Logging\n\n## Retention\n\nApplication logs are kept 30 days.\n"
LONG = b"# Operations\n\n## Retention\n\nApplication logs are kept one year.\n"


async def _base_with_two(client: AsyncClient) -> tuple[Any, dict[str, Any]]:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.conversion import conversions

    await client.post(BASE, json={"slug": "ops", "name": "Ops"})
    for name, data in (("short.md", SHORT), ("long.md", LONG)):
        sent = await client.post(f"{BASE}/ops/documents", files={"file": (name, data)})
        assert sent.status_code == 202, sent.text
    await conversions.drain()
    async with session_scope() as session:
        base = (await session.execute(select(KnowledgeBase))).scalar_one()
        documents = {d.filename: d.id for d in (await session.execute(select(KnowledgeDocument))).scalars()}
    return base, documents


async def _record(
    base_id: str, documents: dict[str, Any], quote_a: str = "Application logs are kept 30 days."
) -> str:
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.conflicts import Finding, Side, record

    async with session_scope() as session:
        base = await session.get(KnowledgeBase, base_id)
        assert base is not None
        found = await record(
            session,
            base,
            Side(documents["short.md"], "short.md", "Logging > Retention", quote_a),
            Side(
                documents["long.md"],
                "long.md",
                "Operations > Retention",
                "Application logs are kept one year.",
            ),
            Finding("contradiction", "Log retention", "30 days against one year.", "fake/judge"),
            datetime.now(UTC),
        )
        return str(found.id)


async def test_a_conflict_found_again_is_the_same_row_and_keeps_its_decision(
    client: AsyncClient, admin: str
) -> None:
    base, documents = await _base_with_two(client)
    first = await _record(base.id, documents)
    page = (await client.get(f"{BASE}/ops/conflicts")).json()
    assert (
        page["counts"]["open"] == 1 and page["items"][0]["a"]["quote"] == "Application logs are kept 30 days."
    )
    decided = await client.post(
        f"{BASE}/ops/conflicts/{first}/decision", json={"state": "dismissed", "reason": "different log kinds"}
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["decided_by"] == "admin@northwind.dev"
    assert await _record(base.id, documents) == first, "the same two sentences are the same conflict"
    page = (await client.get(f"{BASE}/ops/conflicts")).json()
    assert page["counts"] == {"open": 0, "dismissed": 1, "accepted": 0, "resolved": 0}
    again = await client.post(
        f"{BASE}/ops/conflicts/{first}/decision", json={"state": "accepted", "reason": "x y z"}
    )
    assert again.status_code == 409


async def test_a_quoted_sentence_edited_out_resolves_the_conflict_at_the_next_conversion(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.knowledge.conversion import conversions

    base, documents = await _base_with_two(client)
    await _record(base.id, documents)
    replaced = await client.post(
        f"{BASE}/ops/documents",
        files={"file": ("short.md", b"# Logging\n\n## Retention\n\nApplication logs are kept one year.\n")},
    )
    assert replaced.status_code == 202, replaced.text
    await conversions.drain()
    # The new bytes are a new document; the old one is deleted by its curator, and its sentence goes.
    assert (await client.delete(f"{BASE}/ops/documents/{documents['short.md']}")).status_code in (200, 204)
    page = (await client.get(f"{BASE}/ops/conflicts")).json()
    assert page["counts"]["resolved"] == 1, page
    item = page["items"][0]
    assert item["decided_by"] == "platform" and "short.md" in item["decision_reason"]
    assert item["a"]["document_id"] is None, "the document left the base; its name stays"


async def test_a_reconverted_document_that_lost_the_sentence_resolves_its_conflict(
    client: AsyncClient, admin: str
) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import KnowledgeDocument
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.conversion import conversions

    base, documents = await _base_with_two(client)
    await _record(base.id, documents)
    async with session_scope() as session:
        await session.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == documents["long.md"])
            .values(content=b"# Operations\n\n## Retention\n\nApplication logs are kept 30 days.\n")
        )
    assert (await client.post(f"{BASE}/ops/documents/{documents['long.md']}/convert")).status_code in (
        200,
        202,
    )
    await conversions.drain()
    page = (await client.get(f"{BASE}/ops/conflicts")).json()
    assert page["counts"]["resolved"] == 1 and "long.md" in page["items"][0]["decision_reason"]


async def test_who_cannot_read_the_base_sees_no_register_and_a_reader_does_not_decide(
    client: AsyncClient, admin: str
) -> None:
    base, documents = await _base_with_two(client)
    conflict_id = await _record(base.id, documents)
    assert (await client.patch(f"{BASE}/ops", json={"restricted": True})).status_code == 200
    await login(client, "member@northwind.dev")
    assert (await client.get(f"{BASE}/ops/conflicts")).status_code == 404
    decided = await client.post(
        f"{BASE}/ops/conflicts/{conflict_id}/decision", json={"state": "dismissed", "reason": "not mine"}
    )
    assert decided.status_code == 404


async def test_a_reader_reads_the_register_but_does_not_decide(client: AsyncClient, admin: str) -> None:
    base, documents = await _base_with_two(client)
    conflict_id = await _record(base.id, documents)
    await login(client, "member@northwind.dev")
    assert (await client.get(f"{BASE}/ops/conflicts")).status_code == 200
    decided = await client.post(
        f"{BASE}/ops/conflicts/{conflict_id}/decision", json={"state": "dismissed", "reason": "not mine"}
    )
    assert decided.status_code == 403


async def test_the_health_report_counts_the_open_conflicts(client: AsyncClient, admin: str) -> None:
    base, documents = await _base_with_two(client)
    await _record(base.id, documents)
    health = (await client.get(f"{BASE}/ops/health")).json()
    line = next(item for item in health["lines"] if item["key"] == "conflicts_open")
    assert line["count"] == 1 and set(line["items"][0]["name"].split(" ≠ ")) == {"long.md", "short.md"}


def test_the_precision_people_see_waits_for_twenty_closed_conflicts() -> None:
    from tranibor_api.knowledge.conflicts import precision

    assert precision({"open": 5, "dismissed": 3, "accepted": 10, "resolved": 6}) is None
    assert precision({"open": 0, "dismissed": 5, "accepted": 10, "resolved": 5}) == 0.75


def test_the_key_does_not_depend_on_the_order_case_or_spacing_of_the_sides() -> None:
    from tranibor_api.knowledge.conflicts import Side, conflict_key

    a = Side("d1", "a.md", "", "Logs are kept 30 days.")
    b = Side("d2", "b.md", "", "Logs are kept one year.")
    assert conflict_key(a, b) == conflict_key(b, a)
    assert conflict_key(a, Side("d2", "b.md", "", "logs  are kept ONE year.")) == conflict_key(a, b)
    assert conflict_key(a, Side("d2", "b.md", "", "Logs are kept two years.")) != conflict_key(a, b)


async def test_a_search_hit_carries_its_open_conflict_only_where_the_deployment_serves_it(
    client: AsyncClient, admin: str, monkeypatch: Any
) -> None:
    """S88-13: off by default (ADR 0246 §12); on, a hit holding a conflict's sentence names the other side,
    and a dismissed conflict is not carried."""
    from sqlalchemy import select
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.conversion import conversions
    from tranibor_api.knowledge.index import search

    base, documents = await _base_with_two(client)
    assert (await client.patch(f"{BASE}/ops", json={"serving_mode": "index"})).status_code == 200
    await conversions.drain()
    conflict_id = await _record(base.id, documents)

    async def hits() -> list[Any]:
        async with session_scope() as session:
            fresh = (await session.execute(select(KnowledgeBase))).scalar_one()
            return (await search(session, [fresh], "how long are application logs kept")).hits

    assert all(hit.disputed == [] for hit in await hits()), "off by default"
    monkeypatch.setattr(get_settings(), "knowledge_disputed_hits", True)
    short = next(hit for hit in await hits() if hit.filename == "short.md")
    assert short.disputed == [
        {"filename": "long.md", "section": "Operations > Retention", "subject": "Log retention"}
    ]
    decided = await client.post(
        f"{BASE}/ops/conflicts/{conflict_id}/decision",
        json={"state": "dismissed", "reason": "not the same logs"},
    )
    assert decided.status_code == 200, decided.text
    assert all(hit.disputed == [] for hit in await hits()), "a dismissed conflict is not carried"
