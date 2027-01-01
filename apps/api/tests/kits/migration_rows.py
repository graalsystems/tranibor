"""What a migration's test needs to walk it on a database of its own: the configuration, and a row by hand."""

from __future__ import annotations

import pathlib
from typing import Any

from alembic.config import Config
from sqlalchemy import text

API = pathlib.Path(__file__).resolve().parents[2]


def config(url: str) -> Config:
    made = Config(str(API / "alembic.ini"))
    made.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    made.set_main_option("sqlalchemy.url", url)
    return made


def row(connection: Any, table: str, **columns: object) -> None:
    """One row of a table that keeps its creation and update dates."""
    names = [*columns, "created_at", "updated_at"]
    values = [f":{c}" for c in columns] + ["CURRENT_TIMESTAMP"] * 2
    connection.execute(
        text(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join(values)})"), columns
    )
