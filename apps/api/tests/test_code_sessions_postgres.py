"""Does PostgreSQL RLS isolate one organisation's code sessions from another's (ADR 0344, S104-02)?

Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`), as the other `*_postgres` tests do; the
migration under test is the one that creates `code_sessions` and the ledger's `code_session_id`."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select, text
from tranibor_core import utcnow

from .conftest import without_postgres

pytestmark = without_postgres


async def _two_organisations_with_a_session_each(pg_app: Any) -> dict[str, str]:
    from tranibor_api.db.models import CodeSession, Organization, Project, User
    from tranibor_api.db.session import session_scope

    ids: dict[str, str] = {}
    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            org = Organization(slug=slug, name=slug.upper())
            user = User(email=f"dev@{slug}.test", display_name=slug)
            session.add_all([org, user])
            await session.flush()
            project = Project(
                org_id=org.id,
                slug="billing-api",
                name="B",
                status="active",
                config={"slug": "billing-api", "org": slug},
            )
            session.add(project)
            await session.flush()
            now = utcnow()
            row = CodeSession(
                org_id=org.id,
                project_id=project.id,
                user_id=user.id,
                tool="claude-code",
                place="local",
                credential="gateway",
                status="open",
                opened_at=now,
                expires_at=now + timedelta(hours=8),
                last_seen_at=now,
            )
            session.add(row)
            await session.flush()
            ids[slug] = row.id
    return ids


async def test_a_session_sees_the_code_sessions_of_its_organisations_only(pg_app: Any) -> None:
    from tranibor_api.db.models import CodeSession
    from tranibor_api.db.session import session_scope

    ids = await _two_organisations_with_a_session_each(pg_app)
    async with session_scope() as session:  # no scope: the omission opens nothing
        assert (await session.execute(select(CodeSession))).scalars().all() == []
    async with session_scope(orgs=["a"]) as session:
        assert [r.id for r in (await session.execute(select(CodeSession))).scalars()] == [ids["a"]]
        assert await session.get(CodeSession, ids["b"]) is None
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(CodeSession))).scalars().all()) == 2


async def test_another_organisations_session_cannot_be_written(pg_app: Any) -> None:
    from tranibor_api.db.models import CodeSession
    from tranibor_api.db.session import session_scope

    ids = await _two_organisations_with_a_session_each(pg_app)
    async with session_scope(orgs=["a"]) as session:
        updated = await session.execute(
            text("UPDATE code_sessions SET status = 'revoked' WHERE id = :id"), {"id": ids["b"]}
        )
        assert updated.rowcount == 0  # type: ignore[attr-defined]
    async with session_scope(orgs="*") as session:
        row = await session.get(CodeSession, ids["b"])
        assert row is not None and row.status == "open"


async def test_the_table_is_under_forced_row_level_security(pg_app: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        flags = (
            await session.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'code_sessions'"
                )
            )
        ).one()
        assert tuple(flags) == (True, True)
        policies = (
            (
                await session.execute(
                    text("SELECT policyname FROM pg_policies WHERE tablename = 'code_sessions' ORDER BY 1")
                )
            )
            .scalars()
            .all()
        )
        assert list(policies) == ["code_sessions_org_isolation", "code_sessions_project_wall"]
