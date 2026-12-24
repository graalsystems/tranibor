# SPDX-License-Identifier: Apache-2.0
"""The migration of ADR 0365 on SQLite: its triggers are still there at the head (a later batch migration of
`knowledge_documents` would drop them), and a downgrade refuses to lose an original."""

from __future__ import annotations

import pathlib

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from tranibor_api.config import get_settings
from tranibor_api.migrate import configuration

BEFORE = "8d1f4b6a2c93"
DOCUMENT = (
    "INSERT INTO knowledge_documents (id, org_id, knowledge_base_id, source, filename, title, mime, "
    "size_bytes, digest, status, object_key) VALUES ('d', 'o', 'b', 'upload', 'f', 'f', 't', 1, 'x', "
    "'ready', 'knowledge/o/k')"
)


def test_the_migration_lays_its_triggers_and_refuses_to_lose_an_original(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "originals.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    try:
        command.upgrade(configuration(), "heads")
        engine = create_engine(f"sqlite:///{database}")
        with engine.begin() as connection:
            connection.execute(text(DOCUMENT))
        with pytest.raises(RuntimeError, match="originals restore"):
            command.downgrade(configuration(), BEFORE)
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM knowledge_documents"))
            keys = list(connection.execute(text("SELECT key FROM object_deletions")).scalars())
        command.downgrade(configuration(), BEFORE)
        command.upgrade(configuration(), "heads")
    finally:
        get_settings.cache_clear()
    assert keys == ["knowledge/o/k"]
