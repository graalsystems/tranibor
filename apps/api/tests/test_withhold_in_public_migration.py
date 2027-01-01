"""The migration that adds `work_items.withhold_in_public` (TRANIBOR-21, ADR 0402): false for every row
already there, dropped again by the downgrade."""

from __future__ import annotations

import pathlib

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from tranibor_api.config import get_settings

API = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "8f2a6c41d9b7"
AFTER = "3e7b1d9f4a62"


def _config(url: str) -> Config:
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def _columns(url: str) -> set[str]:
    with create_engine(url).connect() as connection:
        return {row[1] for row in connection.execute(text("PRAGMA table_info(work_items)")).all()}


def test_up_gives_false_to_existing_rows_and_down_drops_the_column(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "migrated.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    url = f"sqlite:///{database}"
    try:
        command.upgrade(_config(url), BEFORE)
        before = _columns(url)
        with create_engine(url).begin() as connection:
            connection.execute(text("PRAGMA foreign_keys=OFF"))
            # Every column the row needs and the table does not default, filled by its type.
            needed = {
                row[1]: row[2]
                for row in connection.execute(text("PRAGMA table_info(work_items)")).all()
                if row[3] and row[4] is None
            }
            values = {
                name: {"id": "w1", "tracker_key": "K-1"}.get(name, "[]" if "JSON" in kind.upper() else 0)
                if "CHAR" not in kind.upper() and "TEXT" not in kind.upper()
                else {"id": "w1", "tracker_key": "K-1"}.get(name, "x")
                for name, kind in needed.items()
            }
            values.update(created_at="2026-01-01", updated_at="2026-01-01")
            connection.execute(
                text(
                    f"INSERT INTO work_items ({', '.join(values)})"
                    f" VALUES ({', '.join(':' + n for n in values)})"
                ),
                values,
            )
        command.upgrade(_config(url), AFTER)
        with create_engine(url).connect() as connection:
            marked = connection.execute(text("SELECT withhold_in_public FROM work_items")).scalar_one()
        after = _columns(url)
        command.downgrade(_config(url), BEFORE)
        downgraded = _columns(url)
        command.upgrade(_config(url), "head")
    finally:
        get_settings.cache_clear()

    assert "withhold_in_public" not in before
    assert "withhold_in_public" in after and not marked
    assert "withhold_in_public" not in downgraded
