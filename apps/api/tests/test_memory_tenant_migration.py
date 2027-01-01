# SPDX-License-Identifier: Apache-2.0
"""`projects.memory_tenant` (S112-03): every project made before keeps its slug, so no memory moves, two
projects of one slug included. On SQLite, and on PostgreSQL under forced row-level security."""

from __future__ import annotations

import asyncio
import pathlib
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.ext.asyncio import create_async_engine
from tranibor_api.config import get_settings
from tranibor_api.db.models import Project

from .conftest import PG_URL, _administer, _app_url, _prepare_postgres, without_postgres

API = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "b41d7c09e6a2"
AFTER = "b5e2c8a4f190"


def _config(url: str) -> Config:
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def _seed(connection: Connection) -> None:
    """Two organisations, each with a project `devis`, as the schema before the revision holds them."""
    if connection.dialect.name == "postgresql":
        connection.execute(text("SELECT set_config('app.current_orgs', '*', true)"))
    for org in ("o1", "o2"):
        connection.execute(
            text(
                "INSERT INTO organizations (id, slug, name, settings, created_at, updated_at) "
                "VALUES (:id, :id, 'N', '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": org},
        )
        connection.execute(
            text(
                "INSERT INTO projects (id, org_id, slug, name, config, status, provision_state, "
                "workflow_routing, routing_hints, created_at, updated_at) VALUES (:id, :org, 'devis', "
                "'Devis', '{}', 'active', '{}', '[]', '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"id": f"p-{org}", "org": org},
        )


def _made_by_the_previous_release(connection: Connection) -> None:
    """A project inserted without the column, as a replica that does not know it does during an upgrade."""
    if connection.dialect.name == "postgresql":
        connection.execute(text("SELECT set_config('app.current_orgs', '*', true)"))
    connection.execute(
        text(
            "INSERT INTO projects (id, org_id, slug, name, config, status, provision_state, "
            "workflow_routing, routing_hints, created_at, updated_at) VALUES ('p-late', 'o1', 'late', "
            "'Late', '{}', 'active', '{}', '[]', '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )


def _tenants(connection: Connection) -> list[Any]:
    if connection.dialect.name == "postgresql":
        connection.execute(text("SELECT set_config('app.current_orgs', '*', true)"))
    return [tuple(r) for r in connection.execute(text("SELECT id, memory_tenant FROM projects ORDER BY id"))]


def test_the_projects_made_before_keep_their_slug(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "migrated.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    url = f"sqlite:///{database}"
    try:
        command.upgrade(_config(url), BEFORE)
        engine = create_engine(url)
        with engine.begin() as connection:
            _seed(connection)
        command.upgrade(_config(url), AFTER)
        with engine.begin() as connection:
            assert _tenants(connection) == [("p-o1", "devis"), ("p-o2", "devis")]
            _made_by_the_previous_release(connection)
        command.downgrade(_config(url), BEFORE)
        command.upgrade(_config(url), "head")
        engine.dispose()
    finally:
        get_settings.cache_clear()


async def _run(url: str, work: Any) -> Any:
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            return await connection.run_sync(work)
    finally:
        await engine.dispose()


@without_postgres
async def test_the_projects_made_before_keep_their_slug_on_postgresql(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.db import session as db_session

    # The schema belongs to the role the API connects as, as in a deployment: left to the superuser, the
    # tables would outlive this test and refuse every later one of the same worker.
    await _prepare_postgres()
    url = _app_url(PG_URL)
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", url)
    get_settings.cache_clear()
    await db_session.dispose_engine()
    try:
        await asyncio.to_thread(command.upgrade, _config(url), BEFORE)
        await _run(PG_URL, _seed)
        await asyncio.to_thread(command.upgrade, _config(url), AFTER)
        assert await _run(PG_URL, _tenants) == [("p-o1", "devis"), ("p-o2", "devis")]
        await _run(PG_URL, _made_by_the_previous_release)
        await asyncio.to_thread(command.downgrade, _config(url), BEFORE)
        await asyncio.to_thread(command.upgrade, _config(url), "head")
    finally:
        await db_session.dispose_engine()
        await _administer(PG_URL, "DROP SCHEMA public CASCADE", "CREATE SCHEMA public")
        get_settings.cache_clear()


def test_a_project_that_names_no_tenant_is_never_read_under_its_slug_alone() -> None:
    assert Project(org_id="o1", slug="devis").own_memory_tenant == "o1.devis"
    assert Project(org_id="o1", slug="devis", memory_tenant="devis").own_memory_tenant == "devis"
