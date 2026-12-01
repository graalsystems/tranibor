"""The stored events' former type prefix leaves the rows (ADR 0226, R9c, window closed in 0.32.0).

An `events` row written before 0.30.0 carries the former prefix; 0.32.0 reads only `tranibor.`, so
the migration rewrites the type of every such row, leaves every other type alone (an inbound type, a type
already new, a type that only contains the former name), and a second run changes nothing. Played on SQLite.
"""

from __future__ import annotations

import importlib.util
import pathlib
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from tranibor_api.config import get_settings

API = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "c629b27b85f6"
AFTER = "adb964c7b22c"
NOW = "2026-12-01 14:00:00"


def _config(url: str) -> Config:
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def _migration() -> Any:
    path = API / "src/tranibor_api/migrations/versions/20261201_1400_event_types_take_the_new_name.py"
    spec = importlib.util.spec_from_file_location("event_types_take_the_new_name", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_former_event_types_are_rewritten_idempotently(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "events.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    url = f"sqlite:///{database}"
    engine = create_engine(url)
    written = {
        "e1": "choregos.workitem.state_changed",
        "e2": "choregos.release.frozen",
        "e3": "tranibor.run.finished",
        "e4": "scm.pr.opened",
        "e5": "x.choregos.y",
    }
    try:
        command.upgrade(_config(url), BEFORE)
        with engine.begin() as connection:
            for ident, type_ in written.items():
                connection.execute(
                    text("INSERT INTO events (id, type, payload, ts) VALUES (:i, :t, '{}', :n)"),
                    {"i": ident, "t": type_, "n": NOW},
                )
        command.upgrade(_config(url), AFTER)
        with engine.connect() as connection:
            types = dict(connection.execute(text("SELECT id, type FROM events")).all())
        assert types == {
            "e1": "tranibor.workitem.state_changed",
            "e2": "tranibor.release.frozen",
            "e3": "tranibor.run.finished",
            "e4": "scm.pr.opened",
            "e5": "x.choregos.y",
        }
        with engine.begin() as connection:
            assert _migration().upgrade_rows(connection) == 0, "a second run changes nothing"
    finally:
        engine.dispose()
        get_settings.cache_clear()
