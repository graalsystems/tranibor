# SPDX-License-Identifier: Apache-2.0
"""The migration that makes a head remember its installation, down and up again over rows, on PostgreSQL
(S95-08; `20261214_1000_artifact_head_installation`).

`test_migrations_postgres.py` replays every migration over an empty schema. This one replays the newest over
rows: the upgrade fills `installation_id` from the discussion a head names when that discussion still exists
and is its owner's, under forced row-level security, and leaves it null otherwise (a discussion already gone,
someone else's discussion); the downgrade drops the column and its index and keeps the heads; and the fill is
the same when the upgrade is played again.

Runs only against a real PostgreSQL (`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`).
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from alembic import command

from .conftest import PG_URL, _administer, _app_url, _prepare_postgres, without_postgres

pytestmark = [without_postgres, pytest.mark.filterwarnings("ignore:Did not recognize type 'vector'")]

REVISION = "5e2a8c4d9f17"
BEFORE = "3b9d5f7a1c84"
SEED = (
    "INSERT INTO organizations (id, slug, name, settings) VALUES ('o1', 'northwind', 'Northwind', '{}')",
    "INSERT INTO users (id, email, display_name, is_service) VALUES "
    "('u1', 'ada@example.org', 'Ada', false), ('u2', 'bob@example.org', 'Bob', false)",
    "INSERT INTO projects (id, org_id, slug, name, status, config, provision_state) "
    "VALUES ('p1', 'o1', 'space', 'Space', 'active', '{}', '{}')",
    *(
        "INSERT INTO agent_sessions (id, org_id, project_id, agent_slug, agent_version, user_id, status, "
        "model, messages, responses, tool_calls, cost_usd, expires_at, kind, installation_id) VALUES "
        f"('{conversation}', 'o1', 'p1', 'ask', 1, '{user}', 'open', '', '[]', 0, 0, 0, now(), "
        f"'{kind}', '{installation}')"
        for conversation, user, kind, installation in (
            ("conv-mine", "u1", "conversation", "i1"),
            ("conv-theirs", "u2", "conversation", "i2"),
            ("session-mine", "u1", "session", "i3"),
        )
    ),
    *(
        "INSERT INTO artifact_heads (id, org_id, owner_user_id, origin, name, kept_at) "
        f"VALUES ('{head}', 'o1', 'u1', '{origin}', 'plan', now())"
        for head, origin in (
            ("h-mine", "conv-mine"),
            ("h-gone", "conv-gone"),
            ("h-theirs", "conv-theirs"),
            ("h-session", "session-mine"),
        )
    ),
)


async def _fetch(statement: str) -> list[tuple[Any, ...]]:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        return [tuple(row.values()) for row in await connection.fetch(statement)]
    finally:
        await connection.close()


async def _column() -> bool:
    (row,) = await _fetch(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'artifact_heads' AND column_name = 'installation_id'), "
        "to_regclass('public.ix_artifact_heads_installation_id') IS NOT NULL"
    )
    return all(row)


async def test_the_migration_fills_the_installation_and_goes_down_and_up_again(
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
    filled = [("h-gone", None), ("h-mine", "i1"), ("h-session", None), ("h-theirs", None)]
    try:
        # `migrations/env.py` calls `asyncio.run()`, refused inside a running loop: a thread each.
        await asyncio.to_thread(command.upgrade, config, BEFORE)
        await _administer(PG_URL, *SEED)
        assert not await _column()

        await asyncio.to_thread(command.upgrade, config, REVISION)
        assert await _column()
        assert await _fetch("SELECT id, installation_id FROM artifact_heads ORDER BY id") == filled, (
            "its owner's living discussion only: not one that is gone, someone else's, or a session"
        )

        await asyncio.to_thread(command.downgrade, config, BEFORE)
        assert not await _column(), "the column and its index are dropped"
        assert len(await _fetch("SELECT id FROM artifact_heads")) == 4, "the heads survive"

        await asyncio.to_thread(command.upgrade, config, "heads")
        assert await _column()
        assert await _fetch("SELECT id, installation_id FROM artifact_heads ORDER BY id") == filled
    finally:
        await db_session.dispose_engine()
        await _administer(PG_URL, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
        reset_settings_cache()
