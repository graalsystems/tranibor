"""Every migration, down and up again, on a real PostgreSQL (S40-22c).

`test_migrations.py` plays the round trip on SQLite only, and the PostgreSQL suite of the CI
(`TRANIBOR_TEST_SUITE_ON_POSTGRES`) only ever goes up. A `downgrade` that SQLite accepts can fail
on PostgreSQL (an enum type left behind, a policy that still names a dropped column, a batch
operation that does not exist there): nothing ran one before this test. It runs whenever
`TRANIBOR_TEST_DATABASE_URL` names a PostgreSQL, as the CI's `python` job does.
"""

from __future__ import annotations

import asyncio
import itertools
from datetime import UTC, datetime
from typing import Any

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy.ext.asyncio import create_async_engine
from tranibor_api.db.models import Base, is_core_object

from .conftest import PG_URL, _administer, _app_url, _prepare_postgres, without_postgres

#: `embedding_vec` is a pgvector column the reflection does not know: said once, not a failure.
pytestmark = [without_postgres, pytest.mark.filterwarnings("ignore:Did not recognize type 'vector'")]

#: What the comparison reports that is a dialect detail, not a schema disagreement.
DIALECT_NOISE = ("modify_type", "modify_default", "modify_nullable", "modify_comment")

#: What the knowledge index migration adds on PostgreSQL only and the ORM does not describe, on
#: purpose (`KnowledgeChunk`, ADR 0051): the generated `search_tsv`, its GIN index, `embedding_vec`.
#: Likewise the GIN index of the conversation search (S63-55): a function index the ORM cannot spell
#: on SQLite, checked present below.
SEARCH_INDEX = "ix_agent_sessions_search_text"
#: And the per-language `search_tsv_lang` with its GIN index (S93-04): filled at indexing with the base's
#: text-search configuration, so no generated expression the ORM could spell.
POSTGRES_ONLY = {
    "search_tsv",
    "ix_knowledge_chunks_search_tsv",
    "search_tsv_lang",
    "ix_knowledge_chunks_search_tsv_lang",
    "embedding_vec",
    SEARCH_INDEX,
}


def _postgres_only(difference: Any) -> bool:
    if not isinstance(difference, tuple):
        return False
    if difference[0] == "remove_index":
        return str(difference[1].name) in POSTGRES_ONLY
    if difference[0] == "remove_column":
        return str(difference[3].name) in POSTGRES_ONLY
    return False


def _differences(connection: Any) -> list[Any]:
    context = MigrationContext.configure(connection, opts={"include_object": is_core_object})
    return [
        difference
        for difference in compare_metadata(context, Base.metadata)
        if not (isinstance(difference, list) and difference and str(difference[0][0]) in DIALECT_NOISE)
        and not (isinstance(difference, tuple) and str(difference[0]) in DIALECT_NOISE)
        and not _postgres_only(difference)
    ]


async def _tables() -> set[str]:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        rows = await connection.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    finally:
        await connection.close()
    return {row["tablename"] for row in rows}


async def _types() -> set[str]:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        rows = await connection.fetch(
            "SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace "
            "WHERE n.nspname = 'public' AND t.typtype = 'e'"
        )
    finally:
        await connection.close()
    return {row["typname"] for row in rows}


async def _compare() -> list[Any]:
    engine = create_async_engine(_app_url(PG_URL))
    try:
        async with engine.connect() as connection:
            return await connection.run_sync(_differences)
    finally:
        await engine.dispose()


async def _postgres_only_missing() -> set[str]:
    """What of `POSTGRES_ONLY` the migrated base lacks: the comparison skips them by name, this does
    not. `embedding_vec` is expected only where the image carries pgvector."""
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        columns = await connection.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'knowledge_chunks'"
        )
        indexes = await connection.fetch(
            "SELECT indexname FROM pg_indexes WHERE tablename IN ('knowledge_chunks', 'agent_sessions')"
        )
        vector = await connection.fetchval("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
    finally:
        await connection.close()
    expected = POSTGRES_ONLY if vector else POSTGRES_ONLY - {"embedding_vec"}
    return expected - {row["column_name"] for row in columns} - {row["indexname"] for row in indexes}


async def test_every_migration_goes_down_and_up_again_on_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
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
        await asyncio.to_thread(command.upgrade, config, "heads")
        assert {"runs", "work_items"} <= await _tables()
        assert not await _compare(), "the migrated PostgreSQL schema is not the models' schema"
        assert not await _postgres_only_missing(), "skipped by the comparison, not absent"

        await asyncio.to_thread(command.downgrade, config, "base")
        assert await _tables() <= {"alembic_version"}, "every table must be dropped on the way down"
        assert not await _types(), "an enum type outlived the migration that created it"

        await asyncio.to_thread(command.upgrade, config, "heads")
        assert not await _compare(), "the schema after a round trip is not the models' schema"
        assert not await _postgres_only_missing(), "skipped by the comparison, not absent"
    finally:
        await db_session.dispose_engine()
        await _administer(PG_URL, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
        reset_settings_cache()


# ───────────────────────────── over data (S40-22d) ─────────────────────────────

#: The latest migrations, newest first, each with what its downgrade drops. Seeded at the newest,
#: walked down one step at a time over the rows, then up again to the heads: every row a migration
#: did not create must survive both ways, and what it created goes with its downgrade, as its
#: docstring says.
WINDOW: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("d9f1b3c5e7a2", ("a2a_push_configs",)),
    ("c7e9a1b3d5f8", ("runs.inputs_from", "runs.initiated_by", "work_items.initiated_by")),
    ("b7d1f3a5c9e2", ("connector_operations.result_max_bytes",)),
    ("e4a6c8d0b2f1", ("knowledge_grants", "knowledge_bases.restricted")),
    ("b3c5d7e9f1a2", ("knowledge_distillation_parts",)),
)

#: One row in each table the window touches, and in what they hang from, in the order of their
#: foreign keys. A JSON value is a string: asyncpg sends it as `jsonb` text.
NOW = datetime.now(UTC)
SEED: tuple[tuple[str, dict[str, Any]], ...] = (
    ("organizations", {"id": "o1", "slug": "northwind", "name": "Northwind", "settings": "{}"}),
    ("users", {"id": "u1", "email": "ada@example.org", "display_name": "Ada", "is_service": False}),
    (
        "projects",
        {
            "id": "p1",
            "org_id": "o1",
            "slug": "billing-api",
            "name": "Billing",
            "config": "{}",
            "status": "active",
        }
        | {"provision_state": "{}"},
    ),
    (
        "work_items",
        {
            "id": "w1",
            "project_id": "p1",
            "tracker_key": "BIL-1",
            "title": "Add credit notes",
            "state": "build",
        }
        | {"paused": False, "allowed_paths": "[]", "totals": "{}", "documents": "[]"}
        | {"initiated_by": "a2a:ada@example.org"},
    ),
    (
        "runs",
        {"id": "r1", "work_item_id": "w1", "project_id": "p1", "stage_role": "builder", "attempt": 1}
        | {"status": "succeeded", "tokens": "{}", "cost_usd": 0.25, "allowed_paths": "[]"}
        | {"initiated_by": "a2a:ada@example.org", "inputs_from": '["r0"]'},
    ),
    (
        "org_connectors",
        {"id": "c1", "org_id": "o1", "name": "tracker", "kind": "mcp", "type": "internal", "config": "{}"}
        | {"status": "ok", "created_at": NOW, "updated_at": NOW},
    ),
    (
        "connector_operations",
        {
            "id": "op1",
            "org_id": "o1",
            "connector_id": "c1",
            "name": "search",
            "access": "read",
            "policy": "allow",
        }
        | {"groups": "[]", "created_at": NOW, "updated_at": NOW, "result_max_bytes": 4096},
    ),
    ("api_tokens", {"id": "t1", "user_id": "u1", "name": "partner", "hash": "h", "scopes": '["a2a"]'}),
    (
        "a2a_push_configs",
        {"id": "pc1", "org_id": "o1", "work_item_id": "w1", "api_token_id": "t1", "client": "partner"}
        | {"config_id": "cfg", "url": "https://hooks.example.org/a2a", "attempts": 0},
    ),
    (
        "knowledge_bases",
        {
            "id": "kb1",
            "org_id": "o1",
            "slug": "handbook",
            "name": "Handbook",
            "scope": "org",
            "projects": "[]",
        }
        | {"groups": "[]", "serving_mode": "files", "status": "active", "restricted": True},
    ),
    (
        "knowledge_grants",
        {"id": "g1", "org_id": "o1", "knowledge_base_id": "kb1", "subject_type": "person"}
        | {"subject": "ada@example.org", "role": "reader"},
    ),
    (
        "knowledge_documents",
        {"id": "d1", "org_id": "o1", "knowledge_base_id": "kb1", "source": "upload", "filename": "ledger.md"}
        | {
            "title": "Ledger",
            "mime": "text/markdown",
            "size_bytes": 20,
            "digest": "sha256:0",
            "status": "indexed",
        },
    ),
    (
        "knowledge_chunks",
        {"id": "k1", "org_id": "o1", "knowledge_base_id": "kb1", "document_id": "d1", "ordinal": 0}
        | {"heading_path": "[]", "body": "Credit notes ledger", "text": "credit notes ledger"},
    ),
    (
        "knowledge_distillation_parts",
        {"id": "dp1", "org_id": "o1", "knowledge_base_id": "kb1", "digest": "sha256:1", "model": "model"}
        | {"part_index": 0, "documents": "[]", "characters": 20, "cost_usd": 0.01, "status": "done"},
    ),
)


async def _seed(rows: tuple[tuple[str, dict[str, Any]], ...] = SEED) -> None:
    """As the superuser: the rows are the test's, not a request's, and RLS does not apply."""
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        for table, row in rows:
            places = ", ".join(f"${i}" for i in range(1, len(row) + 1))
            await connection.execute(
                f"INSERT INTO {table} ({', '.join(row)}) VALUES ({places})", *row.values()
            )
    finally:
        await connection.close()


#: What no migration of the window created: it must read the same at every step, down and up.
KEPT = (
    "SELECT title, state FROM work_items WHERE id = 'w1'",
    "SELECT status, cost_usd FROM runs WHERE id = 'r1'",
    "SELECT name, access FROM connector_operations WHERE id = 'op1'",
    "SELECT name, scopes::text FROM api_tokens WHERE id = 't1'",
    "SELECT slug, scope FROM knowledge_bases WHERE id = 'kb1'",
    "SELECT text FROM knowledge_chunks WHERE id = 'k1' AND search_tsv @@ to_tsquery('simple', 'ledger')",
)

#: The chunk's vector, read the same way at every step (S40-22e): the window must not touch it.
EMBEDDING = "SELECT embedding_vec::text FROM knowledge_chunks WHERE id = 'k1' AND embedding_vec IS NOT NULL"


async def _fetch(*queries: str) -> list[list[tuple[Any, ...]]]:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        return [[tuple(row) for row in await connection.fetch(query)] for query in queries]
    finally:
        await connection.close()


async def _columns(table: str) -> set[str]:
    [rows] = await _fetch(f"SELECT column_name FROM information_schema.columns WHERE table_name = '{table}'")
    return {str(row[0]) for row in rows}


async def _dropped(what: str) -> bool:
    table, _, column = what.partition(".")
    if column:
        return column not in await _columns(table)
    return table not in await _tables()


async def _walk(
    config: Any, window: tuple[tuple[str, tuple[str, ...]], ...], queries: tuple[str, ...]
) -> list[Any]:
    """Walks `window` down one revision at a time over the rows the caller seeded at its newest revision,
    each step checking what its downgrade drops and that `queries` read the same; returns what they read."""
    from alembic.script import ScriptDirectory

    scripts = ScriptDirectory.from_config(config)
    kept = await _fetch(*queries)
    assert all(kept), "every seeded row reads back, the chunk found by its generated `search_tsv`"
    for revision, drops in window:
        script = scripts.get_revision(revision)
        assert script is not None and "downgrade" in (script.module.__doc__ or "").lower(), (
            f"{revision} drops {', '.join(drops)} on the way down: its docstring says so"
        )
        assert isinstance(script.down_revision, str), (
            f"{revision} must follow one revision: the window is a chain"
        )
        await asyncio.to_thread(command.downgrade, config, script.down_revision)
        for what in drops:
            assert await _dropped(what), f"{what} outlived the downgrade of {revision}"
        assert await _fetch(*queries) == kept, (
            f"the downgrade of {revision} lost or changed a row it did not create"
        )
    return kept


def test_every_window_is_a_chain() -> None:
    """A window is one revision after the other, newest first: a gap would make one step downgrade several
    migrations at once and check none of them (S93-09)."""
    from alembic.script import ScriptDirectory
    from tranibor_api.migrate import configuration

    scripts = ScriptDirectory.from_config(configuration())
    for window in (WINDOW, KNOWLEDGE_WINDOW):
        revisions = [revision for revision, _ in window]
        for newer, older in itertools.pairwise(revisions):
            script = scripts.get_revision(newer)
            assert script is not None and script.down_revision == older, f"{newer} does not follow {older}"


async def test_the_latest_migrations_go_down_and_up_again_over_data(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.migrate import configuration

    await _prepare_postgres()
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", _app_url(PG_URL))
    reset_settings_cache()
    await db_session.dispose_engine()
    config = configuration()
    try:
        await asyncio.to_thread(command.upgrade, config, WINDOW[0][0])
        await _seed()
        vector = "embedding_vec" in await _columns("knowledge_chunks")
        if vector:  # S40-22e: only where the image carries pgvector, as `_postgres_only_missing` says
            await _administer(
                PG_URL, "UPDATE knowledge_chunks SET embedding_vec = '[0.25,0.5,1]' WHERE id = 'k1'"
            )
        queries = (*KEPT, EMBEDDING) if vector else KEPT
        kept = await _walk(config, WINDOW, queries)

        await asyncio.to_thread(command.upgrade, config, "heads")
        assert await _fetch(*queries) == kept, "the upgrade back to the heads lost or changed a row"
        assert not await _compare(), "the schema after the round trip over data is not the models' schema"
        chain, cap, restricted, created = await _fetch(
            "SELECT w.initiated_by, r.initiated_by, r.inputs_from"
            " FROM work_items w JOIN runs r ON r.work_item_id = w.id",
            "SELECT result_max_bytes FROM connector_operations WHERE id = 'op1'",
            "SELECT restricted FROM knowledge_bases WHERE id = 'kb1'",
            "SELECT (SELECT count(*) FROM a2a_push_configs) + (SELECT count(*) FROM knowledge_grants)"
            " + (SELECT count(*) FROM knowledge_distillation_parts)",
        )
        assert chain == [(None, None, None)], "no backfill: the access record says the initiator is unknown"
        assert cap == [(None,)], "no backfill: the operation is back to the platform's default cap"
        assert restricted == [(False,)], "an unrestricted base, as before the grants existed"
        assert created == [(0,)], "what a downgrade dropped does not come back"
    finally:
        await _clean()


#: The newest migrations (S93-03, S93-04, ADR 0291), the same walk over their own rows: a base that has a
#: language, an external index and chunks with a `search_tsv_lang`.
KNOWLEDGE_WINDOW: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("a4c8e2f61b57", ("knowledge_bases.language", "knowledge_chunks.search_tsv_lang")),
    (
        "9d2f6b8a4c13",
        ("knowledge_bases.index_backend", "knowledge_bases.index_connector", "knowledge_bases.index_config"),
    ),
    ("8c3e5a7d1f92", ("assistant_tool_bindings.disabled_operations",)),
)


async def test_the_knowledge_migrations_go_down_and_up_again_over_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S93-09: the language and the external-index columns, with the rows that carry them: a base that
    names a language and chunks with a `search_tsv_lang` at the newest revision, then one step at a time
    down to the revision before them, then up again."""
    config = await _migrate_as_the_job(monkeypatch)
    try:
        await asyncio.to_thread(command.upgrade, config, KNOWLEDGE_WINDOW[0][0])
        await _seed()
        await _administer(
            PG_URL,
            "UPDATE knowledge_bases SET language = 'french', index_backend = 'builtin' WHERE id = 'kb1'",
            "UPDATE knowledge_chunks SET text = 'les factures du dossier' WHERE id = 'k1'",  # lang: fr-ok
            "UPDATE knowledge_chunks SET search_tsv_lang = to_tsvector('french', text) WHERE id = 'k1'",
        )
        stemmed_before = await _fetch(
            "SELECT b.language, c.search_tsv_lang::text FROM knowledge_bases b JOIN knowledge_chunks c"
            " ON c.knowledge_base_id = b.id WHERE b.id = 'kb1'"
        )
        assert stemmed_before == [[("french", "'dossi':4 'factur':2 'le':1")]], (
            "a French base, its chunk stemmed"
        )
        queries = tuple(q for q in KEPT if "to_tsquery('simple', 'ledger')" not in q)
        queries += (
            "SELECT id FROM knowledge_chunks WHERE id = 'k1'"
            " AND search_tsv @@ to_tsquery('simple', 'factures')",
        )
        kept = await _walk(config, KNOWLEDGE_WINDOW, queries)

        await asyncio.to_thread(command.upgrade, config, "heads")
        assert await _fetch(*queries) == kept, "the upgrade back to the heads lost or changed a row"
        assert not await _compare(), "the schema after the round trip over data is not the models' schema"
        assert not await _postgres_only_missing(), "the language column and its index are back"
        language, stemmed, external = await _fetch(
            "SELECT language FROM knowledge_bases WHERE id = 'kb1'",
            "SELECT search_tsv_lang::text FROM knowledge_chunks WHERE id = 'k1'",
            "SELECT index_backend, index_connector, index_config::text FROM knowledge_bases WHERE id = 'kb1'",
        )
        assert language == [("simple",)], "a base searches as `simple` again: its language was not kept"
        assert stemmed == [(None,)], "the chunk's stemmed text is empty again, as for a `simple` base"
        assert external == [("builtin", None, None)], "no external index: the base is a built-in one"
    finally:
        await _clean()


#: The revision that folds the stored text of the knowledge search (#3084), and the one before it.
FOLDING, BEFORE_FOLDING = "5e1a9c3f7b20", "9a4c2e7b1d58"
#: Which spellings of a French chunk's words its two text-search vectors match, in that order.
SPELLINGS = tuple(
    f"SELECT count(*) FROM knowledge_chunks WHERE id = 'k1' AND {column} @@ to_tsquery({config}, '{word}')"
    for column, config, word in (
        ("search_tsv", "'simple'", "éléments"),  # lang: fr-ok
        ("search_tsv", "'simple'", "elements"),
        ("search_tsv", "'simple'", "4412"),
        ("search_tsv_lang", "'french'", "élément"),  # lang: fr-ok
        ("search_tsv_lang", "'french'", "element"),
    )
)


async def test_the_folding_migration_rebuilds_both_vectors_and_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """#3084: the generated `search_tsv` is computed again over the folded text, and the `search_tsv_lang`
    of a base of a language is refilled with the text as written and folded, as the migration job's role
    under forced RLS; the downgrade gives back the vectors over the text as written."""
    config = await _migrate_as_the_job(monkeypatch)
    try:
        await asyncio.to_thread(command.upgrade, config, BEFORE_FOLDING)
        await _seed()
        await _administer(
            PG_URL,
            "UPDATE knowledge_bases SET language = 'french' WHERE id = 'kb1'",
            "UPDATE knowledge_chunks SET text = 'les éléments ZX-4412' WHERE id = 'k1'",  # lang: fr-ok
            "UPDATE knowledge_chunks SET search_tsv_lang = to_tsvector('french', text) WHERE id = 'k1'",
        )
        assert await _fetch(*SPELLINGS) == [[(n,)] for n in (1, 0, 0, 1, 0)], "before: as written only"
        await asyncio.to_thread(command.upgrade, config, FOLDING)
        assert await _fetch(*SPELLINGS) == [[(n,)] for n in (0, 1, 1, 1, 1)], (
            "`search_tsv` holds the folded words (the search folds its query too) and the number alone, "
            "`search_tsv_lang` both spellings"
        )
        assert not await _postgres_only_missing(), "`search_tsv` and its GIN index are back"
        await asyncio.to_thread(command.downgrade, config, BEFORE_FOLDING)
        assert await _fetch(*SPELLINGS) == [[(n,)] for n in (1, 0, 0, 1, 0)], "the downgrade gives them back"
        assert not await _postgres_only_missing()
    finally:
        await _clean()


#: The revision that records a chunk's embedding model (#2854).
EMBEDDING_MODEL = "7b4d2e9a1c63"


async def test_the_chunks_that_hold_a_vector_are_marked_with_the_current_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#2854: a chunk that holds a vector is marked with the model the deployment embeds with now, as the
    migration job's role under forced RLS; a chunk without one is not; the downgrade drops the column."""
    from tranibor_api.config import get_settings
    from tranibor_api.knowledge.embeddings import embedding_model, get_embedder

    config = await _migrate_as_the_job(monkeypatch)
    try:
        await asyncio.to_thread(command.upgrade, config, FOLDING)
        await _seed()
        await _administer(
            PG_URL,
            "UPDATE knowledge_chunks SET embedding = '[0.25, 0.5, 1.0]' WHERE id = 'k1'",
            "INSERT INTO knowledge_chunks (id, org_id, knowledge_base_id, document_id, ordinal, "
            "heading_path, body, text) VALUES ('k2', 'o1', 'kb1', 'd1', 1, '[]', 'no vector', 'no vector')",
        )
        await asyncio.to_thread(command.upgrade, config, EMBEDDING_MODEL)
        embedder = get_embedder(get_settings())
        model = embedder.model if embedder is not None else embedding_model(get_settings())
        [marked] = await _fetch("SELECT id, embedding_model FROM knowledge_chunks ORDER BY id")
        assert marked == [("k1", model), ("k2", None)]
        await asyncio.to_thread(command.downgrade, config, FOLDING)
        assert "embedding_model" not in await _columns("knowledge_chunks")
    finally:
        await _clean()


# ───────────────────────────── as the migration job (S40-22e) ─────────────────────────────
#
# The chart's Job migrates as the API's own role (`tests/charts/test_migration_hook.py`), under
# forced RLS: a data step sees only the organisations the session opened. Every test here migrates
# as that role, over rows seeded by the superuser, and reads the result back as the superuser.


async def _migrate_as_the_job(monkeypatch: pytest.MonkeyPatch) -> Any:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.migrate import configuration

    await _prepare_postgres()
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", _app_url(PG_URL))
    reset_settings_cache()
    await db_session.dispose_engine()
    return configuration()


async def _clean() -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session

    await db_session.dispose_engine()
    await _administer(PG_URL, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
    reset_settings_cache()


async def test_the_migration_role_is_held_by_rls(monkeypatch: pytest.MonkeyPatch) -> None:
    """What the tests below rely on: the role the Job uses sees no row of an organisation it did
    not open, and every row once it opens them all, as the data steps do."""
    import asyncpg

    config = await _migrate_as_the_job(monkeypatch)
    try:
        await asyncio.to_thread(command.upgrade, config, "heads")
        # At the heads a project names its memory tenant; the rows of `SEED` are also seeded at older ones.
        (table, project), organization_and_user = SEED[2], SEED[:2]
        await _seed((*organization_and_user, (table, project | {"memory_tenant": project["slug"]})))
        connection = await asyncpg.connect(_app_url(PG_URL).replace("postgresql+asyncpg://", "postgresql://"))
        try:
            role = await connection.fetchrow(
                "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
            )
            unseen = await connection.fetchval("SELECT count(*) FROM projects")
            async with connection.transaction():
                await connection.execute("SELECT set_config('app.current_orgs', '*', true)")
                opened = await connection.fetchval("SELECT count(*) FROM projects")
        finally:
            await connection.close()
        assert tuple(role) == (False, False), "the migration role neither is a superuser nor bypasses RLS"
        assert (unseen, opened) == (0, 1)
    finally:
        await _clean()


#: An older data migration (2026-10-05): two active versions of one workflow are folded into the
#: newest, which the project names as its default and its unpinned work items pin.
PINNED_BEFORE = "f6b8d0e2a4c6"
PINNED = "a7c9e1f3b5d8"
PINNED_SEED: tuple[tuple[str, dict[str, Any]], ...] = (
    SEED[0],
    (
        "projects",
        {"id": "p1", "org_id": "o1", "slug": "billing-api", "name": "Billing", "config": "{}"}
        | {"status": "active", "provision_state": "{}"},
    ),
    *(
        (
            "workflow_defs",
            {"id": f"wf{version}", "project_id": "p1", "name": "default", "version": version}
            | {
                "source": "yaml",
                "yaml": "",
                "json": "{}",
                "checksum": f"sha256:{version}",
                "is_active": True,
            },
        )
        for version in (1, 2)
    ),
    (
        "work_items",
        {
            "id": "w1",
            "project_id": "p1",
            "tracker_key": "BIL-1",
            "title": "Add credit notes",
            "state": "build",
        }
        | {"paused": False, "allowed_paths": "[]", "totals": "{}", "documents": "[]"},
    ),
)


async def test_an_older_data_migration_rewrites_rows_under_rls(monkeypatch: pytest.MonkeyPatch) -> None:
    config = await _migrate_as_the_job(monkeypatch)
    try:
        await asyncio.to_thread(command.upgrade, config, PINNED_BEFORE)
        await _seed(PINNED_SEED)
        await asyncio.to_thread(command.upgrade, config, PINNED)
        active, default, pinned = await _fetch(
            "SELECT id FROM workflow_defs WHERE is_active ORDER BY id",
            "SELECT default_workflow FROM projects WHERE id = 'p1'",
            "SELECT workflow_def_id FROM work_items WHERE id = 'w1'",
        )
        assert active == [("wf2",)], "the older active version is retired, as a request would see it"
        assert default == [("default",)] and pinned == [("wf2",)], "the rows were rewritten, not skipped"
    finally:
        await _clean()


#: The release channels' downgrade (2026-10-17) deletes the pins a channel carries before the
#: version becomes required again.
CHANNELS = "c1e3a5b7d9f2"
CHANNELS_SEED: tuple[tuple[str, dict[str, Any]], ...] = (
    *PINNED_SEED[:2],
    *(
        (
            "agents",
            {"id": agent, "org_id": "o1", "slug": agent, "kind": "internal", "display_name": agent}
            | {"status": "active"},
        )
        for agent in ("builder", "reviewer")
    ),
    (
        "agent_versions",
        {
            "id": "av1",
            "agent_id": "builder",
            "org_id": "o1",
            "version": 1,
            "spec": "{}",
            "checksum": "sha256:1",
        },
    ),
    *(
        (
            "project_agents",
            {"id": pin, "project_id": "p1", "org_id": "o1", "agent_id": agent, "overrides": "{}"} | ref,
        )
        for pin, agent, ref in (
            ("pa-version", "builder", {"version": 1}),
            ("pa-channel", "reviewer", {"channel": "stable"}),
        )
    ),
)


async def test_a_downgrade_deletes_rows_under_rls(monkeypatch: pytest.MonkeyPatch) -> None:
    from alembic.script import ScriptDirectory

    config = await _migrate_as_the_job(monkeypatch)
    try:
        await asyncio.to_thread(command.upgrade, config, CHANNELS)
        await _seed(CHANNELS_SEED)
        script = ScriptDirectory.from_config(config).get_revision(CHANNELS)
        assert script is not None
        await asyncio.to_thread(command.downgrade, config, str(script.down_revision))
        [pins] = await _fetch("SELECT id, version FROM project_agents ORDER BY id")
        assert pins == [("pa-version", 1)], "the channel pin is deleted, the version pin kept"
    finally:
        await _clean()


async def test_the_catalogue_agents_get_their_plugin_under_rls(monkeypatch: pytest.MonkeyPatch) -> None:
    """S43-09: the provenance rewrite and the `org_plugins` rows, as the migrating role sees them."""
    from .test_catalogue_provenance_migration import (
        AFTER,
        AUTHORS,
        BEFORE,
        BEFORE_AUTHORS,
        PLUGINS,
        SEED,
        SKILL_AUTHORS,
        check_upgraded,
    )

    config = await _migrate_as_the_job(monkeypatch)
    try:
        await asyncio.to_thread(command.upgrade, config, BEFORE)
        await _seed(SEED)
        await asyncio.to_thread(command.upgrade, config, AFTER)
        check_upgraded(*await _fetch(AUTHORS, SKILL_AUTHORS, PLUGINS))
        await asyncio.to_thread(command.downgrade, config, BEFORE)
        authors, _, plugins = await _fetch(AUTHORS, SKILL_AUTHORS, PLUGINS)
        assert authors == BEFORE_AUTHORS and plugins == [], "the downgrade ran under the same scope"
    finally:
        await _clean()


#: The notice channels become connectors' names (S94-02, ADR 0294 §2): settings, orders and what was sent.
NOTICES_BEFORE = "a4c8e2f61b57"
NOTICES = "b7e3c95d1a24"
NOTICES_SEED: tuple[tuple[str, dict[str, Any]], ...] = (
    (
        "organizations",
        {"id": "o1", "slug": "northwind", "name": "Northwind"}
        | {"settings": '{"notice_connectors": {"teams": "bot", "email": "relay"}}'},
    ),
    ("users", {"id": "u1", "email": "ada@example.org", "display_name": "Ada", "is_service": False}),
    *(
        (
            "org_connectors",
            {"id": name, "org_id": "o1", "name": name, "kind": kind, "type": type_, "config": "{}"}
            | {"status": "ok", "created_at": NOW, "updated_at": NOW},
        )
        for name, kind, type_ in (("bot", "chat", "teams"), ("relay", "notify", "email"))
    ),
    (
        "notice_channels",
        {"id": "nc1", "org_id": "o1", "user_id": "u1", "channels": '["email", "slack", "web_push"]'},
    ),
    (
        "personal_notices",
        {"id": "n1", "org_id": "o1", "user_id": "u1", "kind": "human_step", "reference": "r1"}
        | {"payload": "{}", "status": "sent", "channel": "email", "next_attempt_at": NOW, "outcomes": "[]"},
    ),
)


async def test_the_notice_channels_become_connectors_and_back_under_rls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = await _migrate_as_the_job(monkeypatch)
    read = (
        "SELECT settings::text FROM organizations",
        "SELECT channels::text FROM notice_channels",
        "SELECT channel FROM personal_notices",
    )
    try:
        await asyncio.to_thread(command.upgrade, config, NOTICES_BEFORE)
        await _seed(NOTICES_SEED)
        await asyncio.to_thread(command.upgrade, config, NOTICES)
        assert await _fetch(*read[:2]) == [
            [('{"notice_connectors": ["bot", "relay"]}',)],
            [('["relay", "web_push"]',)],
        ]
        longer = "a-relay-named-with-more-than-sixteen-letters"
        await _administer(
            PG_URL,
            f"UPDATE org_connectors SET name = '{longer}' WHERE id = 'relay'",
            f'UPDATE organizations SET settings = \'{{"notice_connectors": ["{longer}"]}}\'',
            f"UPDATE notice_channels SET channels = '[\"{longer}\"]'",
            f"UPDATE personal_notices SET channel = '{longer}'",
        )
        await asyncio.to_thread(command.downgrade, config, NOTICES_BEFORE)
        assert await _fetch(*read) == [
            [(f'{{"notice_connectors": {{"email": "{longer}"}}}}',)],
            [('["email"]',)],
            [("email",)],
        ]
        await asyncio.to_thread(command.upgrade, config, "heads")
    finally:
        await _clean()
