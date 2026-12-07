"""S88-09 on PostgreSQL with pgvector: the audit's neighbours come from the embeddings stored in
`embedding_vec`, not from shared words, where the JSON column is empty. Runs where
`TRANIBOR_TEST_DATABASE_URL` names a database whose image carries pgvector; skipped otherwise."""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import without_postgres

DOCUMENTS = (
    ("a.md", "# A\n\n## Retention\n\nApplication logs are kept 30 days.\n"),
    ("b.md", "# B\n\n## Retention\n\nApplication logs are kept one year.\n"),
)


@without_postgres
async def test_the_audit_reads_the_embeddings_pgvector_holds(pg_app: Any) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge import audit, index

    async with session_scope(orgs="*") as session:
        if not await index.has_vector_column(session):
            pytest.skip("this database has no pgvector column")
        org = Organization(slug="a", name="A")
        session.add(org)
        await session.flush()
        base = KnowledgeBase(
            org_id=org.id, slug="kb", name="KB", scope="org", projects=[], groups=[], serving_mode="index"
        )
        session.add(base)
        await session.flush()
        ids = []
        for name, markdown in DOCUMENTS:
            document = KnowledgeDocument(
                org_id=org.id, knowledge_base_id=base.id, filename=name, title=name, mime="text/markdown",
                size_bytes=len(markdown), digest=f"sha256:{name}", markdown=markdown, status="ready",
            )  # fmt: skip
            session.add(document)
            await session.flush()
            ids.append(document.id)
    for document_id in ids:
        assert await index.index_document("a", document_id) >= 1
    async with session_scope(orgs=["a"]) as session:
        base = (await session.execute(select(KnowledgeBase))).scalar_one()
        passages, vectors = await audit._passages(session, base)
    assert passages and set(vectors) == {p.chunk_id for p in passages}, "every chunk's vector is read"
    assert all(len(v) > 1 for v in vectors.values())
    summary = await audit.run_audit("a", base.id, "admin@a.dev")
    assert summary["mode"] == "embedding" and summary["conflicts"] == 1
