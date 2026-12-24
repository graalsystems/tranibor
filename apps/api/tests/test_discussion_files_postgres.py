# SPDX-License-Identifier: Apache-2.0
"""On PostgreSQL the base of discussion files is hidden by the DATABASE, not only by the application (S63-69).

A restrictive policy gives a `personal` base, its documents and its chunks to the platform scope and to the
person whose personal space owns it. An organisation scope that names someone else, or no one, reads none of
it. Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from .conftest import without_postgres

pytestmark = without_postgres


async def _people_and_a_file(pg_app: Any) -> tuple[str, str, str]:
    from tranibor_api.db.models import KnowledgeChunk, KnowledgeDocument, Membership, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import discussion_files

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        owner = User(oidc_sub="dev|owner@a.test", email="owner@a.test", display_name="owner")
        other = User(oidc_sub="dev|admin@a.test", email="admin@a.test", display_name="admin")
        session.add_all([org, owner, other])
        await session.flush()
        # Both are members: a person's files live in their space, and only a member has one (ADR 0348 §2).
        session.add_all(
            [Membership(org_id=org.id, user_id=who.id, role="contributor") for who in (owner, other)]
        )
        await session.flush()
        base = await discussion_files.files_base(session, org.id, owner.id)
        document = KnowledgeDocument(
            org_id=org.id,
            knowledge_base_id=base.id,
            filename="plan.md",
            title="plan.md",
            source="discussion",
            mime="text/markdown",
            size_bytes=3,
            digest="d" * 64,
            content=b"abc",
            status="ready",
            created_by="owner@a.test",
            markdown="# Plan\n\nsecret",
        )
        session.add(document)
        await session.flush()
        session.add(
            KnowledgeChunk(
                org_id=org.id,
                knowledge_base_id=base.id,
                document_id=document.id,
                ordinal=0,
                body="secret",
                text="secret",
            )
        )
        return owner.id, other.id, base.id


async def test_only_the_owner_and_the_platform_read_the_base(pg_app: Any) -> None:
    from tranibor_api.db.models import KnowledgeBase, KnowledgeChunk, KnowledgeDocument
    from tranibor_api.db.session import name_the_user, session_scope

    owner, other, base_id = await _people_and_a_file(pg_app)

    async def seen(user: str | None, orgs: Any = ("a",)) -> tuple[int, int, int]:
        async with session_scope(orgs=list(orgs) if orgs != "*" else "*") as session:
            if user is not None:
                await name_the_user(session, user)
            counts = []
            for model in (KnowledgeBase, KnowledgeDocument, KnowledgeChunk):
                counts.append(len((await session.execute(select(model.id))).scalars().all()))
            return counts[0], counts[1], counts[2]

    assert await seen(owner) == (1, 1, 1), "its owner reads the base, its documents and its chunks"
    assert await seen(other) == (0, 0, 0), "a member of the organisation who is not the owner reads none"
    assert await seen(None) == (0, 0, 0), "nor a session that names no one"
    assert await seen(None, "*") == (1, 1, 1), "the platform scope (retention, migrations) reads it"
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, other)
        assert await session.get(KnowledgeBase, base_id) is None, "not even by identifier"
