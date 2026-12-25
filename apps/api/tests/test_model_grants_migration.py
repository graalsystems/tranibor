"""The migration of the grants and the requests (S106-40, ADR 0384): the two tables appear empty, nothing of
the catalogue changes, and the downgrade takes them away."""

from __future__ import annotations

import pathlib

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from tranibor_api.config import get_settings

API = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "9a4c7e2d5b18"
AFTER = "b6d3f8a1c472"
TABLES = {"model_requests", "model_catalogue_grants"}


def _config(url: str) -> Config:
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def test_the_two_tables_come_empty_and_go_with_the_downgrade(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "migrated.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    url = f"sqlite:///{database}"
    try:
        command.upgrade(_config(url), BEFORE)
        engine = create_engine(url)
        assert not TABLES & set(inspect(engine).get_table_names())
        before = {c["name"] for c in inspect(engine).get_columns("model_catalogue")}
        command.upgrade(_config(url), AFTER)
        inspector = inspect(engine)
        assert set(inspector.get_table_names()) >= TABLES
        assert {c["name"] for c in inspector.get_columns("model_catalogue")} == before
        with engine.connect() as connection:
            for table in sorted(TABLES):
                assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0
        engine.dispose()
        command.downgrade(_config(url), BEFORE)
        assert not TABLES & set(inspect(create_engine(url)).get_table_names())
        command.upgrade(_config(url), "head")
    finally:
        get_settings.cache_clear()
