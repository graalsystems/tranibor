"""A migration does not wait without limit for a lock on PostgreSQL, and is run again when it gave up."""

from __future__ import annotations

from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine
from tranibor_api.migrate import run_under_lock_timeout

from .conftest import PG_URL, without_postgres


def test_another_database_is_left_alone() -> None:
    ran: list[str] = []
    statements: list[str] = []
    engine = sa.create_engine("sqlite://")
    sa.event.listen(
        engine, "before_cursor_execute", lambda c, cur, statement, *r: statements.append(statement)
    )
    with engine.connect() as connection:
        run_under_lock_timeout(connection, lambda: ran.append("up"), timeout_s=5, retries=3)
    assert ran == ["up"] and statements == []


@without_postgres
async def test_a_held_lock_is_given_up_on_then_taken_once_released() -> None:
    engine = create_async_engine(PG_URL)
    try:
        async with engine.connect() as holder, engine.connect() as migrating:
            await holder.execute(sa.text("DROP TABLE IF EXISTS lock_probe"))
            await holder.execute(sa.text("CREATE TABLE lock_probe (id int)"))
            await holder.commit()

            def add_a_column(connection: sa.Connection, attempts: list[int], release: Any) -> None:
                attempts.append(1)
                if len(attempts) == 2:
                    release()
                with connection.begin():
                    connection.execute(sa.text("ALTER TABLE lock_probe ADD COLUMN n int"))

            async def run(retries: int, release_on_retry: bool) -> int:
                await holder.execute(sa.text("LOCK TABLE lock_probe IN ACCESS SHARE MODE"))
                attempts: list[int] = []

                def upgrade(connection: sa.Connection) -> None:
                    from sqlalchemy.util import await_only

                    release = (lambda: await_only(holder.rollback())) if release_on_retry else (lambda: None)
                    run_under_lock_timeout(
                        connection,
                        lambda: add_a_column(connection, attempts, release),
                        timeout_s=0.2,
                        retries=retries,
                        pause_s=0,
                    )

                try:
                    await migrating.run_sync(upgrade)
                finally:
                    await migrating.rollback()
                    await holder.rollback()
                return len(attempts)

            with pytest.raises(sa.exc.DBAPIError, match="lock timeout"):
                await run(retries=1, release_on_retry=False)
            assert await run(retries=2, release_on_retry=True) == 2
            await holder.execute(sa.text("DROP TABLE lock_probe"))
            await holder.commit()
    finally:
        await engine.dispose()
