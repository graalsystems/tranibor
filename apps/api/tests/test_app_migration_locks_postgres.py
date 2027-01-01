# SPDX-License-Identifier: Apache-2.0
"""The migration of apps (`e7a14c9b2d35`) on the tables a running API writes (S112-11), on PostgreSQL.

`user_sessions` is written at every sign-in and `agent_sessions` at every turn: no index is built and no
foreign key is checked while a lock that stops those writes is held, and the wall is built table by table,
each lock held for one statement."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine
from tranibor_testkit.api import PG_URL, _administer, _app_url, _prepare_postgres

from .conftest import without_postgres

pytestmark = [without_postgres, pytest.mark.filterwarnings("ignore:Did not recognize type 'vector'")]

REVISION = "e7a14c9b2d35"
BEFORE = "b5e2c8a4f190"
#: The tables that were there, and grow with use.
KEYED = (
    ("agent_sessions", "app_installation_id"),
    ("push_subscriptions", "installation_id"),
    ("user_sessions", "app_installation_id"),
)
BUSY = tuple(table for table, _ in KEYED)


@pytest.fixture
async def before(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    from tranibor_api import migrate
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session

    await _prepare_postgres()
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", _app_url(PG_URL))
    reset_settings_cache()
    await db_session.dispose_engine()
    # `migrations/env.py` calls `asyncio.run()`, refused inside a running loop: a thread each.
    await asyncio.to_thread(migrate.main, ["upgrade", BEFORE])
    yield
    reset_settings_cache()
    await db_session.dispose_engine()


async def _run(action: str, target: str) -> list[str]:
    """The statements and the commits of one run of the migrations, in order."""
    from tranibor_api import migrate

    said: list[str] = []

    def statement(_conn: Any, _cursor: Any, sql: str, *_: Any) -> None:
        said.append(" ".join(sql.split()))

    def committed(_conn: Any) -> None:
        said.append("COMMIT")

    event.listen(Engine, "before_cursor_execute", statement)
    event.listen(Engine, "commit", committed)
    try:
        await asyncio.to_thread(migrate.main, [action, target])
    finally:
        event.remove(Engine, "before_cursor_execute", statement)
        event.remove(Engine, "commit", committed)
    return said


async def _left_to_do() -> list[str]:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("+asyncpg", ""))
    try:
        rows = await connection.fetch(
            "SELECT conname FROM pg_constraint WHERE NOT convalidated UNION ALL "
            "SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid WHERE NOT i.indisvalid"
        )
        indexes = await connection.fetch(
            "SELECT indexname FROM pg_indexes WHERE indexname = ANY($1)",
            [f"ix_{table}_{column}" for table, column in KEYED],
        )
    finally:
        await connection.close()
    assert len(indexes) == len(BUSY), indexes
    return [row[0] for row in rows]


async def test_the_busy_tables_are_indexed_and_checked_without_stopping_their_writes(before: None) -> None:
    said = await _run("upgrade", REVISION)
    indexes = [s for s in said if re.search(rf"^CREATE (UNIQUE )?INDEX .* ON ({'|'.join(BUSY)}) ", s)]
    assert len(indexes) == len(BUSY)
    assert [s for s in indexes if "CONCURRENTLY" not in s] == []
    keys = [s for s in said if re.search(rf"^ALTER TABLE ({'|'.join(BUSY)}) ADD .*FOREIGN KEY", s)]
    assert len(keys) == len(BUSY)
    assert [s for s in keys if not s.endswith("NOT VALID")] == []
    validated = [i for i, s in enumerate(said) if "VALIDATE CONSTRAINT" in s]
    assert len(validated) == len(BUSY)
    altered = max(i for i, s in enumerate(said) if s in keys)
    walled = next(i for i, s in enumerate(said) if re.match(r"CREATE POLICY \w+_project_wall", s))
    assert "COMMIT" in said[altered:walled], "the altered tables are released before the wall is built"
    assert await _left_to_do() == []


async def test_a_run_stopped_after_its_first_part_is_finished_by_the_next(before: None) -> None:
    await _run("upgrade", REVISION)
    # What a run stopped by a lock in its second part leaves: the tables there, the revision not said.
    await _administer(PG_URL, f"UPDATE alembic_version SET version_num = '{BEFORE}'")
    await _administer(PG_URL, "DROP INDEX ix_user_sessions_app_installation_id")

    await _run("upgrade", REVISION)

    assert await _left_to_do() == []


async def test_the_downgrade_bounds_its_waits_too(before: None) -> None:
    await _run("upgrade", REVISION)
    said = await _run("downgrade", BEFORE)
    first = next(i for i, s in enumerate(said) if s.startswith(("DROP", "ALTER")))
    assert any("lock_timeout = '10s'" in s for s in said[:first])
