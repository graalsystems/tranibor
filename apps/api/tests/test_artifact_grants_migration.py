# SPDX-License-Identifier: Apache-2.0
"""The migration that shares an artifact by grant, down and up again over a shared artifact, on PostgreSQL
(S95-06; `20261213_1800_artifact_grants`).

`test_migrations_postgres.py` replays every migration over an empty schema. This one replays the newest over
rows: a head with two revisions, one of them published, a grant and a first-read mark. The downgrade drops
the two tables, the column and the function, and gives back S95-02's two owner-only policies by name, so that
what was shared is its owner's alone again; the head and its revisions survive both ways; and what the
downgrade dropped does not come back.

Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`).
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from alembic import command

from .conftest import PG_URL, _administer, _app_url, _prepare_postgres, without_postgres

pytestmark = [without_postgres, pytest.mark.filterwarnings("ignore:Did not recognize type 'vector'")]

REVISION = "3b9d5f7a1c84"
BEFORE = "7c1e4b9a2d63"
TABLES = ("artifact_heads", "artifacts", "artifact_grants", "artifact_reads")
SHARED = {
    *(f"artifact_heads_shared_{command}" for command in ("select", "insert", "update", "delete")),
    *(f"artifacts_head_shared_{command}" for command in ("select", "insert", "update", "delete")),
    *(f"artifact_grants_named_{command}" for command in ("select", "insert", "update", "delete")),
    "artifact_grants_org_isolation",
    "artifact_reads_org_isolation",
    "artifact_reads_reader_only",
}
OWNER_ONLY = {"artifact_heads_owner_only", "artifacts_head_owner_only"}
SEED = (
    "INSERT INTO organizations (id, slug, name, settings) VALUES ('o1', 'northwind', 'Northwind', '{}')",
    "INSERT INTO users (id, email, display_name, is_service) VALUES "
    "('u1', 'ada@example.org', 'Ada', false), ('u2', 'bob@example.org', 'Bob', false)",
    "INSERT INTO artifact_heads (id, org_id, owner_user_id, origin, name, published_version, published_at) "
    "VALUES ('h1', 'o1', 'u1', 'conv-1', 'plan', 1, now())",
    *(
        "INSERT INTO artifacts (id, org_id, head_id, name, version, type, kind, media_type, digest, size, "
        f"content, run_id, restricted) VALUES ('r{version}', 'o1', 'h1', 'plan', {version}, 'markdown', "
        f"'markdown', 'text/markdown', 'sha256:{str(version) * 64}', 1, '\"v{version}\"', "
        "'assistant:conv-1', false)"
        for version in (1, 2)
    ),
    "INSERT INTO artifact_grants (id, org_id, head_id, owner_user_id, subject_type, subject, role) "
    "VALUES ('g1', 'o1', 'h1', 'u1', 'user', 'u2', 'viewer')",
    "INSERT INTO artifact_reads (id, org_id, head_id, version, reader_user_id) "
    "VALUES ('m1', 'o1', 'h1', 1, 'u2')",
)


async def _fetch(statement: str) -> list[tuple[Any, ...]]:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        return [tuple(row.values()) for row in await connection.fetch(statement)]
    finally:
        await connection.close()


async def _policies() -> set[str]:
    named = ", ".join(f"'{table}'" for table in TABLES)
    rows = await _fetch(f"SELECT policyname FROM pg_policies WHERE tablename IN ({named})")
    return {name for (name,) in rows}


async def _there() -> dict[str, bool]:
    (row,) = await _fetch(
        "SELECT to_regclass('public.artifact_grants') IS NOT NULL, "
        "to_regclass('public.artifact_reads') IS NOT NULL, "
        "EXISTS (SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'artifact_heads' AND column_name = 'published_at'), "
        "EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'tranibor_current_subjects')"
    )
    return dict(zip(("grants", "reads", "published_at", "function"), row, strict=True))


async def _kept() -> list[tuple[Any, ...]]:
    return await _fetch(
        "SELECT h.id, h.owner_user_id, h.published_version, a.version, a.digest FROM artifact_heads h "
        "JOIN artifacts a ON a.head_id = h.id ORDER BY a.version"
    )


async def test_the_migration_goes_down_and_up_again_over_a_shared_artifact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.migrate import configuration

    await _prepare_postgres()
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", _app_url(PG_URL))
    reset_settings_cache()
    await db_session.dispose_engine()
    config = configuration()
    try:
        # `migrations/env.py` calls `asyncio.run()`, refused inside a running loop: a thread each.
        await asyncio.to_thread(command.upgrade, config, REVISION)
        await _administer(PG_URL, *SEED)
        kept = await _kept()
        assert [(row[2], row[3]) for row in kept] == [(1, 1), (1, 2)]
        policies = await _policies()
        assert policies >= SHARED and not policies & OWNER_ONLY
        assert all((await _there()).values())
        forced = await _fetch(
            "SELECT relname FROM pg_class WHERE relname IN ('artifact_grants', 'artifact_reads') "
            "AND relrowsecurity AND relforcerowsecurity ORDER BY relname"
        )
        assert forced == [("artifact_grants",), ("artifact_reads",)], "forced, for the table's owner too"

        await asyncio.to_thread(command.downgrade, config, BEFORE)
        assert not any((await _there()).values()), "the tables, the column and the function are dropped"
        policies = await _policies()
        assert policies >= OWNER_ONLY and not policies & SHARED, (
            "its owner's alone again, by S95-02's policies"
        )
        assert await _kept() == kept, "the head and its revisions survive, `published_version` too"

        await asyncio.to_thread(command.upgrade, config, "heads")
        assert all((await _there()).values())
        policies = await _policies()
        assert policies >= SHARED and not policies & OWNER_ONLY
        assert await _kept() == kept
        assert await _fetch(
            "SELECT (SELECT count(*) FROM artifact_grants), (SELECT count(*) FROM artifact_reads), "
            "(SELECT published_at FROM artifact_heads WHERE id = 'h1')"
        ) == [(0, 0, None)], "what a downgrade dropped does not come back: nobody reads it without a grant"
    finally:
        await db_session.dispose_engine()
        await _administer(PG_URL, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
        reset_settings_cache()
