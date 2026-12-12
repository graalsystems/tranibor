"""`knowledge_bases.index_backend`, `index_connector`, `index_config` (S93-03, migration `9d2f6b8a4c13`).

A base declared before the migration reads as a built-in base (the default), a base can then name an external
index, and the way down drops the three columns and keeps the base."""

from __future__ import annotations

import pathlib
from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from tranibor_api.config import get_settings

API = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "8c3e5a7d1f92"
EXTERNAL = "9d2f6b8a4c13"
NEW = {"index_backend", "index_connector", "index_config"}


def _config(url: str) -> Config:
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def _insert(connection: Any, base_id: str, slug: str) -> None:
    connection.execute(
        text(
            "INSERT INTO knowledge_bases (id, org_id, slug, name, scope, projects, groups, serving_mode, "
            "status, eval_set, restricted, hidden_from_ask, kind, created_at, updated_at) VALUES "
            f"('{base_id}', 'o1', '{slug}', 'B', 'org', '[]', '[]', 'files', 'active', '[]', 0, 0, "
            "'standard', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )


def test_the_external_index_migration_goes_up_and_down_on_sqlite(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "external.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    url = f"sqlite:///{database}"
    engine = create_engine(url)

    def work(step: Callable[[Any], Any]) -> Any:
        with engine.begin() as connection:
            return step(connection)

    def columns(connection: Any) -> set[str]:
        return {c["name"] for c in inspect(connection).get_columns("knowledge_bases")}

    def backends(connection: Any) -> list[tuple[str, str]]:
        return [
            (str(slug), str(backend))
            for slug, backend in connection.execute(
                text("SELECT slug, index_backend FROM knowledge_bases ORDER BY slug")
            )
        ]

    try:
        command.upgrade(_config(url), BEFORE)
        work(
            lambda c: c.execute(
                text(
                    "INSERT INTO organizations (id, slug, name, settings, created_at, updated_at) "
                    "VALUES ('o1', 'northwind', 'V', '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
        )
        work(lambda c: _insert(c, "b1", "before"))
        assert not NEW & work(columns)
        command.upgrade(_config(url), EXTERNAL)
        assert work(columns) >= NEW
        # A base made before reads as a built-in one; an external one can then be declared.
        work(lambda c: _insert(c, "b2", "after"))
        work(
            lambda c: c.execute(
                text(
                    "UPDATE knowledge_bases SET index_backend = 'external', index_connector = 'idx', "
                    "index_config = '{\"project\": \"kb\"}' WHERE slug = 'after'"
                )
            )
        )
        assert work(backends) == [("after", "external"), ("before", "builtin")]
        command.downgrade(_config(url), BEFORE)
        assert not NEW & work(columns)
        assert [
            slug
            for (slug,) in work(
                lambda c: c.execute(text("SELECT slug FROM knowledge_bases ORDER BY slug")).all()
            )
        ] == [
            "after",
            "before",
        ]
        command.upgrade(_config(url), EXTERNAL)
        assert work(backends) == [("after", "builtin"), ("before", "builtin")]
    finally:
        engine.dispose()
        get_settings.cache_clear()
