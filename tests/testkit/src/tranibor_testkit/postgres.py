# SPDX-License-Identifier: Apache-2.0
"""PostgreSQL helpers of the orchestrator's suite and the plugins' (the test kit): a migrated schema and
the application role. A superuser ignores RLS whatever the policies say, so the suite connects as a
non-superuser role, which is what the deployment guarantees too.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from alembic import command

APP_ROLE, APP_PASSWORD = "choregos_app", "app"


def app_url(url: str) -> str:
    """The same database, seen by the non-superuser application role."""
    scheme, rest = url.split("://", 1)
    _, host = rest.rsplit("@", 1)
    return f"{scheme}://{APP_ROLE}:{APP_PASSWORD}@{host}"


async def administer(url: str, *statements: str) -> None:
    """Run statements as the superuser, outside any SQLAlchemy engine."""
    import asyncpg

    connection = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        for statement in statements:
            await connection.execute(statement)
    finally:
        await connection.close()


async def drop_public_schema(url: str) -> None:
    """Drop the `public` schema: its tables first, one statement (so one transaction) each.

    `DROP SCHEMA ... CASCADE` alone locks every object it drops in one transaction: 3283 locks for the 122
    tables of 2026-12-14, where a server on its defaults has room for about 6400. Suites on several workers
    drop theirs at the same moment, and all of them failed with `out of shared memory` (#3136).
    """
    import asyncpg

    connection = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        tables = await connection.fetch(
            "SELECT format('%I.%I', schemaname, tablename) AS name FROM pg_tables WHERE schemaname = 'public'"
        )
        for table in tables:
            await connection.execute(f"DROP TABLE IF EXISTS {table['name']} CASCADE")
        await connection.execute("DROP SCHEMA public CASCADE")
    finally:
        await connection.close()


async def prepare(url: str) -> None:
    """Empty schema, the non-superuser application role, and pgvector when the image has it."""
    await drop_public_schema(url)
    await administer(
        url,
        "CREATE SCHEMA public",
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN "
        f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PASSWORD}' NOSUPERUSER; END IF; "
        "EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL; END $$",
        f"GRANT USAGE, CREATE ON SCHEMA public TO {APP_ROLE}",
    )
    # pgvector is not a trusted extension: a superuser creates it, never the application role.
    # An image without it is a case under test too (the knowledge index serves full-text only).
    with contextlib.suppress(Exception):
        await administer(url, "CREATE EXTENSION IF NOT EXISTS vector")


async def migrate() -> None:
    """The schema by the migration command of the chart's Job (every head)."""
    from tranibor_api.migrate import configuration

    await asyncio.to_thread(command.upgrade, configuration(), "heads")


#: What the schema looks like once Alembic has built it: relations, functions, policies, extensions and
#: the revision. Taken once per process; a test that drops, adds or downgrades anything makes the
#: next `reset()` differ from it and rebuild.
_SCHEMA_FINGERPRINT = """
SELECT coalesce(md5(string_agg(item, ',' ORDER BY item)), '') FROM (
    SELECT 'r' || c.relkind::text || c.relname AS item FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public'
    UNION ALL SELECT 'f' || p.proname FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public'
    UNION ALL SELECT 'p' || polrelid::regclass::text || polname FROM pg_policy
    UNION ALL SELECT 'e' || extname FROM pg_extension
    UNION ALL SELECT 'v' || version_num FROM alembic_version
) AS parts
"""

#: Fails when a migration leaves rows behind in a fresh database (outside `alembic_version`).
_FAIL_ON_MIGRATED_ROWS = """
DO $$ DECLARE name text; found boolean; BEGIN
    FOR name IN SELECT tablename FROM pg_tables
        WHERE schemaname = 'public' AND tablename <> 'alembic_version' LOOP
        EXECUTE format('SELECT EXISTS (SELECT 1 FROM public.%I)', name) INTO found;
        IF found THEN RAISE EXCEPTION 'rows in %', name USING ERRCODE = 'P0001'; END IF;
    END LOOP;
END $$
"""

#: Empty until this process has built the schema once; `False` when a migration seeds rows, which
#: emptying the tables would remove: every test then rebuilds the schema, as it did before.
_built: dict[str, str | bool] = {}


async def _seeded(url: str) -> bool:
    import asyncpg

    try:
        await administer(url, _FAIL_ON_MIGRATED_ROWS)
    except asyncpg.exceptions.RaiseError:
        return True
    return False


async def _query(url: str, statement: str) -> Any:
    import asyncpg

    connection = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        return await connection.fetchval(statement)
    finally:
        await connection.close()


async def empty_every_table(url: str) -> None:
    """Every table but `alembic_version` emptied and its sequences restarted: what dropping the schema and
    migrating again leaves.

    Only the tables that hold rows are touched, a score of them after most tests. `TRUNCATE` of them all gave
    each of the 122 tables and their 500 indexes a new file, between every two tests. The foreign keys and
    the triggers are off for the deletion (`replica`): all that holds rows is emptied together. The `VACUUM`
    gives the emptied tables back their first page, so that the next test's rows are read in the order they
    were written, as from a new table.
    """
    import asyncpg

    connection = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        names = await connection.fetch(
            "SELECT format('%I.%I', schemaname, tablename) AS name FROM pg_tables "
            "WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
        )
        if not names:
            return
        # The names come from the catalogue, quoted by `format('%I')`.
        holds = " UNION ALL ".join(
            f"SELECT '{t['name']}' AS name WHERE EXISTS (SELECT 1 FROM {t['name']})" for t in names
        )
        dirty = [row["name"] for row in await connection.fetch(holds)]
        if dirty:
            deletions = "; ".join(f"DELETE FROM {name}" for name in dirty)
            await connection.execute(f"SET session_replication_role = replica; {deletions}")
            await connection.execute(f"VACUUM {', '.join(dirty)}")
        for row in await connection.fetch(
            "SELECT format('%I.%I', schemaname, sequencename) AS name FROM pg_sequences "
            "WHERE schemaname = 'public' AND last_value IS NOT NULL"
        ):
            await connection.execute(f"ALTER SEQUENCE {row['name']} RESTART")
    finally:
        await connection.close()


async def reset(url: str) -> None:
    """An empty database, migrated by Alembic, the non-superuser role owning it.

    The schema is built once per process (95 migrations, about four seconds) and the following tests
    empty its tables. A test that drops or changes the schema makes it differ from what was built: the
    next call rebuilds it. The caller has set `TRANIBOR_DATABASE_URL` to `app_url(url)` and has reset
    the settings and the engine.
    """
    fingerprint = _built.get("fingerprint")
    if isinstance(fingerprint, str):
        try:
            current = await _query(url, _SCHEMA_FINGERPRINT)
        except Exception:  # schema dropped: no `alembic_version`
            current = None
        if current == fingerprint:
            await empty_every_table(url)
            return
    await prepare(url)
    await migrate()
    seeded = await _seeded(url)
    _built["fingerprint"] = False if seeded else await _query(url, _SCHEMA_FINGERPRINT)
