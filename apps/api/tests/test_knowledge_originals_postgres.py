# SPDX-License-Identifier: Apache-2.0
"""On PostgreSQL the ledger of objects is written by the database under the deleting session's own rights,
and only the platform reads it (ADR 0365). Runs only against a real PostgreSQL
(`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError

from .conftest import without_postgres

pytestmark = without_postgres


async def _two_documents(pg_app: Any) -> None:
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            org = Organization(slug=slug, name=slug.upper())
            session.add(org)
            await session.flush()
            base = KnowledgeBase(org_id=org.id, slug="docs", name="Docs")
            session.add(base)
            await session.flush()
            session.add(
                KnowledgeDocument(
                    org_id=org.id,
                    knowledge_base_id=base.id,
                    filename="d.md",
                    title="d",
                    mime="text/markdown",
                    size_bytes=1,
                    digest=slug,
                    object_key=f"knowledge/{org.id}/{slug}",
                    content_sha256="0" * 64,
                    status="ready",
                )
            )


async def _keys(orgs: Any) -> list[str]:
    from tranibor_api.db.models.object_deletions import ObjectDeletion
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs=orgs) as session:
        return sorted(k.split("/")[-1] for k in (await session.execute(select(ObjectDeletion.key))).scalars())


async def test_an_organisations_session_records_its_deletions_and_reads_none(pg_app: Any) -> None:
    from tranibor_api.db.models import KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope

    await _two_documents(pg_app)
    async with session_scope(orgs=["a"]) as session:
        await session.execute(delete(KnowledgeDocument))  # RLS: its own only
    assert await _keys("*") == ["a"]
    assert await _keys(["a"]) == []
    async with session_scope(orgs="*") as session:
        await session.execute(delete(Organization).where(Organization.slug == "b"))  # the cascade
    assert await _keys("*") == ["a", "b"]


async def test_a_replaced_key_is_recorded_and_an_unchanged_one_is_not(pg_app: Any) -> None:
    from tranibor_api.db.models import KnowledgeDocument
    from tranibor_api.db.session import session_scope

    await _two_documents(pg_app)
    async with session_scope(orgs=["a"]) as session:
        (row,) = (await session.execute(select(KnowledgeDocument))).scalars()
        row.object_key, row.status = row.object_key, "failed"
    assert await _keys("*") == []
    async with session_scope(orgs=["a"]) as session:
        (row,) = (await session.execute(select(KnowledgeDocument))).scalars()
        row.object_key = None
    assert await _keys("*") == ["a"]


async def _write(orgs: Any, key: str) -> None:
    """A plain `INSERT`, as the trigger's: with `RETURNING`, the session would also need to read the row."""
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs=orgs) as session:
        await session.execute(text("INSERT INTO object_deletions (key) VALUES (:key)"), {"key": key})


async def _org_ids() -> dict[str, str]:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}


async def test_a_session_adds_only_a_key_of_its_own_organisation(pg_app: Any) -> None:
    await _two_documents(pg_app)
    ids = await _org_ids()
    await _write(["a"], f"knowledge/{ids['a']}/mine")
    for orgs, key, refusal in (
        (["a"], f"knowledge/{ids['b']}/theirs", "row-level security"),
        (["a"], f"orgs/{ids['a']}/artifact", "row-level security|ck_object_deletions"),
        ("*", "orgs/a/people/u/artifacts/x", "ck_object_deletions"),
    ):
        with pytest.raises(DBAPIError, match=refusal):
            await _write(orgs, key)
    assert await _keys("*") == ["mine"]


async def test_an_organisations_cascades_and_its_own_deletion_record_their_keys(pg_app: Any) -> None:
    from tranibor_api.db.models import KnowledgeBase, Organization
    from tranibor_api.db.session import session_scope

    await _two_documents(pg_app)
    async with session_scope(orgs=["a"]) as session:
        await session.execute(delete(KnowledgeBase))  # the cascade to its documents
        # the scope the trigger borrowed for its insert is given back
        assert (await session.execute(text("SELECT current_setting('app.current_orgs')"))).scalar_one() == "a"
    assert await _keys("*") == ["a"]
    async with session_scope(orgs=["b"]) as session:
        gone = await session.execute(delete(Organization).where(Organization.slug == "b"))
        assert gone.rowcount == 1  # type: ignore[attr-defined]
    assert await _keys("*") == ["a", "b"]


async def test_a_key_of_another_organisation_on_a_row_is_not_recorded(pg_app: Any) -> None:
    from tranibor_api.db.models import KnowledgeDocument
    from tranibor_api.db.session import session_scope

    await _two_documents(pg_app)
    ids = await _org_ids()
    async with session_scope(orgs=["a"]) as session:
        (row,) = (await session.execute(select(KnowledgeDocument))).scalars()
        row.object_key = f"knowledge/{ids['b']}/b"
    assert await _keys("*") == ["a"]  # its own, replaced
    async with session_scope(orgs=["a"]) as session:
        await session.execute(delete(KnowledgeDocument))
    assert await _keys("*") == ["a"]
