"""The organisation policy of `knowledge_chunks` reads the session's organisations once (#3083, ADR 0323).

The policy compared the slug of `org_id`'s organisation with the scope, through a SQL function with a `FROM`
that PostgreSQL does not inline: it ran a sub-select of `organizations` for every chunk a search read. It now
compares `org_id` with the ids of the organisations the scope names, read once per statement (an InitPlan).

Proven here, on a real PostgreSQL, as the non-superuser application role with RLS forced: the same chunks are
visible as before (a scope sees its organisation's, several organisations see theirs, `*` sees all, no scope
sees none, a renamed organisation's new slug sees them and a write into another organisation is refused), and
the plan of the lexical query the knowledge index runs reads the organisations once and calls no per-row
function. NOT proven here: the speed on a large corpus (measured by hand, see the `finding-3083` row of
`docs/plan/status/outside-backlog.md`); the GIN indexes stay unused by the application role (`@@` is not
leakproof, ADR 0323)."""

from __future__ import annotations

from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy import select, text

from .conftest import without_postgres

pytestmark = without_postgres

#: The lexical arm of the knowledge search (`knowledge.index._full_text`, a `simple` base), as it is sent.
LEXICAL = (
    "SELECT id, ts_rank_cd(search_tsv, q) AS rank "
    "FROM knowledge_chunks, to_tsquery('simple', :q) AS q "
    "WHERE knowledge_base_id IN (:a, :b) AND search_tsv @@ q "
    "ORDER BY rank DESC, id LIMIT 20"
)


@pytest.fixture
async def chunks(pg_app: Any) -> dict[str, str]:
    """`a` and `b`, each with a base, a document and a chunk that says `ledger`: slug → base id."""
    from tranibor_api.db.models import KnowledgeBase, KnowledgeChunk, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope

    bases: dict[str, str] = {}
    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            org = Organization(slug=slug, name=slug.upper())
            session.add(org)
            await session.flush()
            base = KnowledgeBase(org_id=org.id, slug="kb", name="KB", scope="org", projects=[], groups=[])
            session.add(base)
            await session.flush()
            document = KnowledgeDocument(
                org_id=org.id,
                knowledge_base_id=base.id,
                filename="n.md",
                title="n",
                mime="text/markdown",
                size_bytes=1,
                digest=f"sha256:{slug}",
            )
            session.add(document)
            await session.flush()
            session.add(
                KnowledgeChunk(
                    org_id=org.id,
                    knowledge_base_id=base.id,
                    document_id=document.id,
                    ordinal=0,
                    heading_path=[],
                    body=f"ledger of {slug}",
                    text=f"ledger of {slug}",
                )
            )
            bases[slug] = base.id
    return bases


async def _bodies(orgs: list[str] | str | None) -> list[str]:
    from tranibor_api.db.models import KnowledgeChunk
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs=orgs) as session:
        return sorted((await session.execute(select(KnowledgeChunk.body))).scalars())


async def test_a_scope_sees_the_chunks_of_its_organisations_only(chunks: dict[str, str]) -> None:
    assert await _bodies(["a"]) == ["ledger of a"]
    assert await _bodies(["b"]) == ["ledger of b"]
    assert await _bodies(["a", "b"]) == ["ledger of a", "ledger of b"]
    assert await _bodies("*") == ["ledger of a", "ledger of b"]
    assert await _bodies(None) == [], "without a scope, nothing"
    assert await _bodies(["nobody"]) == []


async def test_a_renamed_organisation_still_sees_its_chunks(chunks: dict[str, str]) -> None:
    """The policy compares current slugs, as the function did: after `a` becomes `z`, `z` sees them."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.org_aliases import keep_old_slug
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (await session.execute(select(Organization).where(Organization.slug == "a"))).scalar_one()
        org.slug = "z"
        await keep_old_slug(session, org, "a", "test")
    assert await _bodies(["z"]) == ["ledger of a"]
    assert await _bodies(["b"]) == ["ledger of b"]


async def test_a_scope_cannot_write_a_chunk_into_another_organisation(chunks: dict[str, str]) -> None:
    from tranibor_api.db.models import KnowledgeChunk, KnowledgeDocument
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        document = (
            await session.execute(
                select(KnowledgeDocument).where(KnowledgeDocument.knowledge_base_id == chunks["b"])
            )
        ).scalar_one()
        org_b, document_b = document.org_id, document.id
    with pytest.raises(sa.exc.DBAPIError, match="row-level security"):
        async with session_scope(orgs=["a"]) as session:
            session.add(
                KnowledgeChunk(
                    org_id=org_b,
                    knowledge_base_id=chunks["b"],
                    document_id=document_b,
                    ordinal=1,
                    heading_path=[],
                    body="planted",
                    text="planted",
                )
            )
    assert await _bodies("*") == ["ledger of a", "ledger of b"]


def _scans(node: dict[str, Any], table: str) -> list[dict[str, Any]]:
    """Every node of a JSON plan that reads `table`, its sub-plans included."""
    own = [node] if node.get("Relation Name") == table else []
    return own + [scan for child in node.get("Plans", []) for scan in _scans(child, table)]


async def test_the_lexical_query_reads_the_organisations_once_not_per_chunk(chunks: dict[str, str]) -> None:
    """The plan the application role gets: the organisations are an InitPlan, and the scan of the chunks calls
    no function per row. With the old policy, the slug function (`…_org_slug(org_id)`) sat in that scan's
    filter."""
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs=["a"]) as session:
        found = (await session.execute(text(LEXICAL), {"q": "ledger", **chunks})).scalars().all()
        [[plan]] = (
            await session.execute(text(f"EXPLAIN (FORMAT JSON) {LEXICAL}"), {"q": "ledger", **chunks})
        ).all()
    assert len(found) == 1, "a's chunk only"
    [scan] = _scans(plan[0]["Plan"], "knowledge_chunks")
    read = " ".join(str(scan.get(key, "")) for key in ("Filter", "Index Cond", "Recheck Cond"))
    assert "org_id" in read, scan
    assert "_org_slug(" not in read, scan
    assert "InitPlan" in str(plan), plan
