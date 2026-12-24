# SPDX-License-Identifier: Apache-2.0
"""A migration meets a table the running API holds (#3828), on PostgreSQL.

The Job of an upgrade runs while the previous release serves. Its wait for a lock is bounded, and a run a
lock stopped is run again; any other error is not. Runs only against a real PostgreSQL
(`TRANIBOR_TEST_DATABASE_URL`, see `docs/development.md`).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy.exc import DBAPIError

from .conftest import PG_URL, _administer, _app_url, _prepare_postgres, without_postgres

pytestmark = [without_postgres, pytest.mark.filterwarnings("ignore:Did not recognize type 'vector'")]

#: `projects.frozen_at`, the revision that deadlocked on two installations.
REVISION = "5f2c8e1d7a40"
BEFORE = "d25f03454b93"


async def _connect() -> Any:
    import asyncpg

    return await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))


async def _has_frozen_at() -> bool:
    connection = await _connect()
    try:
        return bool(
            await connection.fetchval(
                "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_name = 'projects' AND column_name = 'frozen_at')"
            )
        )
    finally:
        await connection.close()


@pytest.fixture
async def pauses(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[list[float]]:
    """The database just before the revision, short timings, and the pauses taken."""
    from tranibor_api import migrate
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session

    await _prepare_postgres()
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", _app_url(PG_URL))
    reset_settings_cache()
    await db_session.dispose_engine()
    # `migrations/env.py` calls `asyncio.run()`, refused inside a running loop: a thread each.
    await asyncio.to_thread(migrate.main, ["upgrade", BEFORE])
    taken: list[float] = []
    monkeypatch.setattr(migrate, "LOCK_TIMEOUT", "300ms")
    monkeypatch.setattr(migrate, "LOCK_RETRY_PAUSES", (0.1, 0.1))
    monkeypatch.setattr(migrate.time, "sleep", taken.append)
    yield taken
    reset_settings_cache()
    await db_session.dispose_engine()


async def test_a_held_table_stops_the_migration_in_time_and_it_passes_once_freed(
    pauses: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import migrate

    holder = await _connect()
    try:
        held = holder.transaction()
        await held.start()
        await holder.execute("LOCK TABLE projects IN ACCESS SHARE MODE")  # what a request's SELECT holds

        started = time.monotonic()
        with pytest.raises(DBAPIError) as stopped:
            await asyncio.to_thread(migrate.main, ["upgrade", REVISION])
        assert stopped.value.orig.sqlstate == "55P03"  # type: ignore[union-attr]
        assert pauses == [0.1, 0.1], "run again after each pause, then the error is said"
        assert time.monotonic() - started < 60, "never an endless wait"
        assert not await _has_frozen_at(), "a stopped run changed nothing"

        # Freed during the first pause: the next run passes.
        pauses.clear()
        loop = asyncio.get_running_loop()

        def freed(pause: float) -> None:
            pauses.append(pause)
            asyncio.run_coroutine_threadsafe(held.rollback(), loop).result(timeout=10)

        monkeypatch.setattr(migrate.time, "sleep", freed)
        await asyncio.to_thread(migrate.main, ["upgrade", REVISION])
        assert pauses == [0.1]
        assert await _has_frozen_at()
    finally:
        await holder.close()


async def test_a_real_error_is_not_run_again(pauses: list[float]) -> None:
    from tranibor_api import migrate

    # The column is already there: the revision's `ADD COLUMN` fails, and would each time.
    await _administer(PG_URL, "ALTER TABLE projects ADD COLUMN frozen_at timestamptz")

    with pytest.raises(DBAPIError) as failed:
        await asyncio.to_thread(migrate.main, ["upgrade", REVISION])

    assert failed.value.orig.sqlstate == "42701"  # type: ignore[union-attr]  # duplicate_column
    assert pauses == []
