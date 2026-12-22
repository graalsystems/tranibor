"""S88-03 and S88-07 (ADR 0346 §1, §3): a base's health is read from its rows with no model call, one
line per defect naming what it counts; and a `files` base may be indexed without being served by its index.

Each line is tested on a base built with exactly that defect, and is red with its computation removed."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from .conftest import login

BASE = "/api/v1/orgs/northwind/knowledge"
GOOD = "# Policy\n\n## Retention\n\nLogs are kept 30 days.\n"


async def _create(client: AsyncClient, slug: str = "ops", **extra: Any) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    created = await client.post(BASE, json={"slug": slug, "name": slug.title(), **extra})
    assert created.status_code == 201, created.text
    async with session_scope() as session:
        return (
            await session.execute(select(KnowledgeBase.id).where(KnowledgeBase.slug == slug))
        ).scalar_one()


async def _documents(base_id: str, *rows: dict[str, Any]) -> list[str]:
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument
    from tranibor_api.db.session import session_scope

    ids = []
    async with session_scope() as session:
        base = await session.get(KnowledgeBase, base_id)
        assert base is not None
        for n, row in enumerate(rows):
            document = KnowledgeDocument(
                org_id=base.org_id,
                knowledge_base_id=base.id,
                filename=row.get("filename", f"d{n}.md"),
                title=row.get("title", f"D{n}"),
                mime="text/markdown",
                size_bytes=1,
                digest=f"sha256:{base_id}:{n}",
                markdown=row.get("markdown", GOOD),
                status=row.get("status", "ready"),
                warnings=row.get("warnings", []),
                error=row.get("error"),
                source_url=row.get("source_url"),
                converted_at=row.get("converted_at", datetime.now(UTC)),
            )
            session.add(document)
            await session.flush()
            ids.append(document.id)
    return ids


async def _health(client: AsyncClient, slug: str = "ops") -> dict[str, Any]:
    answer = await client.get(f"{BASE}/{slug}/health")
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _line(health: dict[str, Any], key: str) -> tuple[int, list[str]]:
    (line,) = [line for line in health["lines"] if line["key"] == key]
    return line["count"], [item["name"] for item in line["items"]]


async def test_each_defect_is_its_own_line_naming_its_documents(client: AsyncClient, admin: str) -> None:
    base_id = await _create(client)
    soon = (datetime.now(UTC) + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    await _documents(
        base_id,
        {"filename": "fine.md"},
        {"filename": "broken.pdf", "status": "failed", "markdown": None},
        {"filename": "queued.docx", "status": "pending", "markdown": None},
        {"filename": "big.xlsx", "warnings": ["Sheet1: 2 000 of 9 000 rows shown"]},
        {"filename": "flat.pdf", "markdown": "No heading at all, one long paragraph.\n"},
        {"filename": "old.md", "markdown": "---\ntype: Policy\nstatus: deprecated\n---\n# Old\n\nGone.\n"},
        {"filename": "draft.md", "markdown": "---\ntype: Policy\nstatus: draft\n---\n# Draft\n\nSoon.\n"},
        {
            "filename": "stale.md",
            "markdown": "---\ntype: Policy\nstale_after: 2020-01-01T00:00:00Z\n---\n# S\n\nx\n",
        },
        {"filename": "fresh.md", "markdown": f"---\ntype: Policy\nstale_after: {soon}\n---\n# F\n\nx\n"},
    )
    health = await _health(client)
    assert (health["documents"], health["ready"]) == (9, 7)
    assert _line(health, "failed") == (1, ["broken.pdf"])
    assert _line(health, "converting") == (1, ["queued.docx"])
    assert _line(health, "warnings") == (1, ["big.xlsx"])
    assert _line(health, "no_outline") == (1, ["flat.pdf"])
    assert _line(health, "deprecated") == (1, ["old.md"])
    assert _line(health, "draft") == (1, ["draft.md"])
    assert _line(health, "stale") == (1, ["stale.md"])
    assert "score" not in health, "no overall score, by design"


async def test_a_healthy_base_has_every_line_at_zero(client: AsyncClient, admin: str) -> None:
    base_id = await _create(client)
    await _documents(base_id, {"filename": "a.md"}, {"filename": "b.md"})
    await client.put(f"{BASE}/ops/eval", json={"cases": [{"question": "q", "expected": ["a.md"]}]})
    health = await _health(client)
    assert {line["key"]: line["count"] for line in health["lines"]} == {
        "failed": 0,
        "index_failed": 0,
        "converting": 0,
        "warnings": 0,
        "no_outline": 0,
        "deprecated": 0,
        "draft": 0,
        "stale": 0,
        "near_duplicates": 0,
        # inserted here without a conversion, so never signed (S88-06)
        "unsigned": 2,
        "conflicts_open": 0,
        "sources_failing": 0,
        "sources_overdue": 0,
        "left_out": 0,
        "not_in_eval": 1,
    }
    assert _line(health, "not_in_eval") == (1, ["b.md"])


async def test_a_failure_says_why_where_its_original_is_and_whether_a_retry_can_repair_it(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.knowledge.conversion import NO_TEXT

    base_id = await _create(client)
    scanned, slow, _ = await _documents(
        base_id,
        {
            "filename": "scan.pdf",
            "status": "failed",
            "markdown": None,
            "error": NO_TEXT,
            "source_url": "https://files.example/scan.pdf",
        },
        {"filename": "slow.pdf", "status": "failed", "markdown": None, "error": "took longer than 60 s"},
        {"filename": "refused.md", "status": "index_failed", "error": "the model is not enabled for `embed`"},
    )
    health = await _health(client)
    lines = {line["key"]: line for line in health["lines"]}
    assert lines["failed"]["items"] == [
        {
            "id": scanned,
            "name": "scan.pdf",
            "error": NO_TEXT,
            "source_url": "https://files.example/scan.pdf",
            "needs_new_file": True,
        },
        {
            "id": slow,
            "name": "slow.pdf",
            "error": "took longer than 60 s",
            "source_url": None,
            "needs_new_file": False,
        },
    ]
    # Converted but not searchable (#3370): counted, and not among the ready ones.
    assert _line(health, "index_failed") == (1, ["refused.md"])
    assert lines["index_failed"]["items"][0]["error"] == "the model is not enabled for `embed`"
    assert (health["documents"], health["ready"]) == (3, 0)
    listed = (await client.get(f"{BASE}/ops/documents")).json()["items"]
    assert {d["filename"]: d["needs_new_file"] for d in listed} == {
        "scan.pdf": True,
        "slow.pdf": False,
        "refused.md": False,
    }


async def test_a_line_says_whether_it_blocks_improves_or_informs(client: AsyncClient, admin: str) -> None:
    base_id = await _create(client)
    await _documents(base_id, {"filename": "a.md"})
    await client.put(f"{BASE}/ops/eval", json={"cases": [{"question": "q", "expected": ["a.md"]}]})
    levels: dict[str, set[str]] = {}
    for line in (await _health(client))["lines"]:
        levels.setdefault(line["level"], set()).add(line["key"])
    assert levels == {
        "blocking": {"failed", "index_failed", "sources_failing", "sources_overdue", "left_out"},
        "improve": {"warnings", "no_outline", "stale", "near_duplicates", "conflicts_open"},
        "info": {"converting", "deprecated", "draft", "unsigned", "not_in_eval"},
    }


async def test_without_an_eval_set_no_document_is_said_unexpected(client: AsyncClient, admin: str) -> None:
    base_id = await _create(client)
    await _documents(base_id, {"filename": "a.md"}, {"filename": "b.md"})
    health = await _health(client)
    assert "not_in_eval" not in {line["key"] for line in health["lines"]}
    assert health["eval"]["questions"] == 0


async def test_the_list_says_which_base_needs_a_person_in_one_query_each(
    client: AsyncClient, admin: str
) -> None:
    """The list carries what the state of a base is read from, by the report's own rules (S88-22)."""
    from tranibor_api.db.models import KnowledgeBase, KnowledgeConflict, KnowledgeSource
    from tranibor_api.db.session import session_scope

    now = datetime.now(UTC)
    ids = {slug: await _create(client, slug) for slug in ("ops", "calm", "bare")}
    first, second = await _documents(ids["ops"], {"filename": "a.md"}, {"filename": "b.md"})
    async with session_scope() as session:
        base = await session.get(KnowledgeBase, ids["ops"])
        assert base is not None

        def source(slug: str, name: str, **values: Any) -> KnowledgeSource:
            return KnowledgeSource(
                org_id=base.org_id, knowledge_base_id=ids[slug], kind="web", name=name, config={}, **values
            )

        def dispute(n: int, state: str) -> KnowledgeConflict:
            return KnowledgeConflict(
                org_id=base.org_id,
                knowledge_base_id=ids["ops"],
                key=f"{n:064}",
                verdict="contradiction",
                state=state,
                document_a_id=first,
                document_b_id=second,
                filename_a="a.md",
                filename_b="b.md",
                quote_a="30 days",
                quote_b="60 days",
                first_seen=now,
                last_seen=now,
            )

        session.add_all(
            [
                source("ops", "failing", status="failed", last_error="403", last_synced_at=now),
                source("ops", "late", interval_minutes=60, next_sync_at=now - timedelta(hours=3)),
                source("calm", "on-time", interval_minutes=60, next_sync_at=now + timedelta(minutes=30)),
                dispute(1, "open"),
                dispute(2, "open"),
                dispute(3, "dismissed"),
            ]
        )
    with _statements() as seen:
        listed = (await client.get(BASE)).json()["items"]
    told = {
        b["slug"]: (b["sources_count"], b["sources_failing"], b["sources_overdue"], b["conflicts_open"])
        for b in listed
    }
    assert told == {"ops": (2, 1, 1, 2), "calm": (1, 0, 0, 0), "bare": (0, 0, 0, 0)}
    for table in ("knowledge_sources", "knowledge_conflicts"):
        assert sum(f"FROM {table}" in statement for statement in seen) == 1, (
            f"{table}: one query for the list"
        )
    one = (await client.get(f"{BASE}/ops")).json()
    assert (one["sources_failing"], one["sources_overdue"], one["conflicts_open"]) == (1, 1, 2)


async def test_a_line_names_fifty_documents_and_counts_them_all(client: AsyncClient, admin: str) -> None:
    base_id = await _create(client)
    await _documents(base_id, *({"filename": f"f{n:03}.pdf", "status": "failed"} for n in range(60)))
    count, names = _line(await _health(client), "failed")
    assert (count, len(names), names[0]) == (60, 50, "f000.pdf")


async def test_a_source_that_failed_or_is_late_is_said_and_a_manual_one_is_never_late(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import KnowledgeBase, KnowledgeSource
    from tranibor_api.db.session import session_scope

    base_id = await _create(client)
    now = datetime.now(UTC)
    async with session_scope() as session:
        base = await session.get(KnowledgeBase, base_id)
        assert base is not None

        def source(name: str, **values: Any) -> KnowledgeSource:
            return KnowledgeSource(
                org_id=base.org_id, knowledge_base_id=base_id, kind="web", name=name, config={}, **values
            )

        session.add_all(
            [
                source("failing", status="failed", last_error="403 from the site"),
                source("late", interval_minutes=60, next_sync_at=now - timedelta(hours=3)),
                source("on-time", interval_minutes=60, next_sync_at=now - timedelta(minutes=30)),
                source("manual", refresh_mode="manual", next_sync_at=now - timedelta(days=30)),
                source(
                    "cron-late",
                    refresh_mode="cron",
                    refresh_cron="0 3 * * *",
                    next_sync_at=now - timedelta(days=2),
                ),
            ]
        )
    health = await _health(client)
    assert _line(health, "sources_failing") == (1, ["failing"])
    assert _line(health, "sources_overdue") == (2, ["cron-late", "late"])


async def test_the_eval_part_says_when_its_last_run_measured_another_corpus(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    base_id = await _create(client)
    await _documents(base_id, {"filename": "a.md", "converted_at": datetime.now(UTC)})
    async with session_scope() as session:
        base = await session.get(KnowledgeBase, base_id)
        assert base is not None
        base.eval_set = [{"question": "q", "expected": ["a.md"]}]
        base.eval_result = {"recall": 0.5, "hit_at_1": 0.5, "ran_at": "2020-01-01T00:00:00+00:00"}
    evaluation = (await _health(client))["eval"]
    assert evaluation == {
        "questions": 1,
        "ran_at": "2020-01-01T00:00:00+00:00",
        "recall": 0.5,
        "hit_at_1": 0.5,
        "section_recall": None,
        "outdated": True,
    }


@pytest.mark.parametrize(
    ("result", "nothing"),
    [
        # As recorded before `passages` was: a hybrid search of an index that holds a passage returns it.
        ({"mode": "hybrid", "cases": [{"returned": []}, {"returned": []}]}, True),
        ({"mode": "hybrid", "cases": [{"returned": []}, {"returned": ["b.md"]}]}, False),
        # Word search alone may find nothing in a full index: that is a measure.
        ({"mode": "full_text", "cases": [{"returned": []}]}, False),
        ({"mode": "full_text", "passages": 0, "cases": [{"returned": []}]}, True),
        ({"mode": "hybrid", "passages": 4, "cases": [{"returned": []}]}, False),
    ],
)
async def test_an_eval_of_an_empty_index_is_not_a_score_of_zero(
    client: AsyncClient, admin: str, result: dict[str, Any], nothing: bool
) -> None:
    """S88-32: an eval run before the first document was indexed kept a recall of 0 on a base whose search
    finds every answer."""
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    base_id = await _create(client)
    await _documents(base_id, {"filename": "a.md", "converted_at": datetime.now(UTC) - timedelta(hours=1)})
    async with session_scope() as session:
        base = await session.get(KnowledgeBase, base_id)
        assert base is not None
        base.eval_set = [{"question": "q", "expected": ["a.md"]}]
        base.eval_result = {
            "recall": 0.0, "hit_at_1": 0.0, "ran_at": datetime.now(UTC).isoformat(), **result
        }  # fmt: skip
    evaluation = (await _health(client))["eval"]
    assert (evaluation["recall"], evaluation["outdated"]) == ((None, True) if nothing else (0.0, False))


@contextmanager
def _statements() -> Iterator[list[str]]:
    from sqlalchemy import event
    from tranibor_api.db.session import get_engine

    seen: list[str] = []
    engine = get_engine().sync_engine

    def capture(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", capture)


async def test_a_large_base_is_reported_without_loading_its_markdown(client: AsyncClient, admin: str) -> None:
    base_id = await _create(client)
    await _documents(base_id, *({"filename": f"doc-{n:04}.md", "markdown": GOOD * 40} for n in range(2000)))
    started = datetime.now(UTC)
    with _statements() as seen:
        health = await _health(client)
    assert health["ready"] == 2000
    assert datetime.now(UTC) - started < timedelta(seconds=5)
    whole = re.compile(r"knowledge_documents\.markdown(?!\s*(?:LIKE|IS))")
    for statement in seen:
        for found in whole.finditer(statement):
            before = statement[max(0, found.start() - 8) : found.start()]
            assert before.endswith("substr("), f"a statement loads the markdown whole: {statement[:300]}"


async def test_who_cannot_read_the_base_reads_no_health(client: AsyncClient, admin: str) -> None:
    await _create(client)
    assert (await client.patch(f"{BASE}/ops", json={"restricted": True})).status_code == 200
    await login(client, "member@northwind.dev")
    assert (await client.get(f"{BASE}/ops")).status_code == 404
    assert (await client.get(f"{BASE}/ops/health")).status_code == 404


# ───────────────────────────── S88-07: indexed, not served ─────────────────────────────


async def test_a_files_base_indexed_gets_chunks_and_runs_its_eval_yet_is_still_served_as_files(
    client: AsyncClient, admin: str
) -> None:
    from sqlalchemy import func, select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeChunk
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.conversion import conversions
    from tranibor_api.knowledge.index import search
    from tranibor_api.knowledge.serving import _ready, files_of

    await _create(client)
    uploaded = await client.post(f"{BASE}/ops/documents", files={"file": ("retention.md", GOOD.encode())})
    assert uploaded.status_code == 202, uploaded.text
    await conversions.drain()

    async def chunks() -> int:
        async with session_scope() as session:
            return int((await session.execute(select(func.count()).select_from(KnowledgeChunk))).scalar_one())

    async def served() -> Any:
        async with session_scope() as session:
            base = (await session.execute(select(KnowledgeBase))).scalar_one()
            return files_of(await _ready(session, base))

    before = await served()
    assert await chunks() == 0
    assert (await client.post(f"{BASE}/ops/eval/run")).status_code == 409

    turned = await client.patch(f"{BASE}/ops", json={"indexed": True})
    assert turned.status_code == 200, turned.text
    assert turned.json()["indexed"] is True and turned.json()["serving_mode"] == "files"
    await conversions.drain()
    assert await chunks() > 0
    assert await served() == before, "indexing a files base changes nothing a run is served"
    async with session_scope() as session:
        base = (await session.execute(select(KnowledgeBase))).scalar_one()
        assert (await search(session, [base], "logs kept")).hits == [], "search serves index bases only"

    await client.put(
        f"{BASE}/ops/eval",
        json={"cases": [{"question": "how long are logs kept", "expected": ["retention.md"]}]},
    )
    ran = await client.post(f"{BASE}/ops/eval/run")
    assert ran.status_code == 200, ran.text
    assert ran.json()["eval_result"]["recall"] == 1.0

    assert (await client.patch(f"{BASE}/ops", json={"indexed": False})).status_code == 200
    assert await chunks() == 0


async def test_indexing_a_files_base_is_audited(client: AsyncClient, admin: str) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _create(client)
    await client.patch(f"{BASE}/ops", json={"indexed": True})
    async with session_scope() as session:
        actions = list((await session.execute(select(AuditLog.action))).scalars())
    assert "knowledge.index.toggle" in actions


@pytest.mark.parametrize("mode", ["index"])
async def test_an_index_base_is_always_indexed(client: AsyncClient, admin: str, mode: str) -> None:
    await _create(client, serving_mode=mode)
    turned = await client.patch(f"{BASE}/ops", json={"indexed": False})
    assert turned.status_code == 200 and turned.json()["indexed"] is True
