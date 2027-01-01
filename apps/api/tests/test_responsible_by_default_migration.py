"""`default` as the source of a work item's responsible person (S89-98, ADR 0403).

The two checks take one more value and keep refusing any other. Going back, a holder the rule named keeps the
item under a source the former check knows, and the history, which nobody rewrites, is left as it is. On
SQLite and, when a PostgreSQL is there, as the application role under forced row-level security.
"""

from __future__ import annotations

import asyncio
import pathlib
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from tranibor_api.config import get_settings

from .conftest import PG_URL, _app_url, _prepare_postgres, without_postgres
from .kits.migration_rows import config as _config
from .kits.migration_rows import row as _row

BEFORE, REVISION = "9a4c2e7b5d18", "5d1f8b3c7e29"
SINCE = datetime(2026, 12, 31, 10, tzinfo=UTC)
HELD = "UPDATE work_items SET responsible_source = :source WHERE id = 'w1'"
CHANGE = {"work_item_id": "w1", "project_id": "p1", "gesture": "birth", "via": "system"}


def _world(connection: Any) -> None:
    _row(connection, "organizations", id="o1", slug="northwind", name="N", settings="{}")
    _row(connection, "users", id="u1", email="ada@northwind.dev", display_name="Ada", is_service=False)
    _row(
        connection, "projects", id="p1", org_id="o1", slug="dev", name="Dev", config="{}", status="active",
        provision_state="{}",
    )  # fmt: skip
    _row(
        connection, "work_items", id="w1", project_id="p1", tracker_key="k-1", title="T", state="ready",
        paused=False, allowed_paths="[]", totals="{}", documents="{}", responsible_user_id="u1",
        responsible_state="offered", responsible_source="door", responsible_since=SINCE,
    )  # fmt: skip


def _change(connection: Any, id_: str, source: str) -> None:
    connection.execute(
        text(
            "INSERT INTO work_item_responsibility "
            "(id, work_item_id, project_id, to_user_id, state, gesture, source, via, at) VALUES "
            "(:id, :work_item_id, :project_id, 'u1', 'offered', :gesture, :source, :via, CURRENT_TIMESTAMP)"
        ),
        {**CHANGE, "id": id_, "source": source},
    )


def _walk(url: str, do: Callable[[Callable[[Any], Any]], Any]) -> None:
    """`do` runs a function on one connection, in a transaction of its own."""

    def refused(write: Callable[[Any], Any]) -> None:
        with pytest.raises(IntegrityError):
            do(write)

    def held_by(source: str) -> Callable[[Any], Any]:
        return lambda connection: connection.execute(text(HELD), {"source": source})

    def read(connection: Any) -> tuple[Any, Any]:
        held = connection.execute(
            text("SELECT responsible_user_id, responsible_state, responsible_source FROM work_items")
        ).one()
        return tuple(held), connection.execute(text("SELECT source FROM work_item_responsibility")).all()

    config = _config(url)
    command.upgrade(config, BEFORE)
    do(_world)
    refused(held_by("default"))
    refused(lambda c: _change(c, "c0", "default"))

    command.upgrade(config, REVISION)
    do(held_by("default"))
    do(lambda c: _change(c, "c1", "default"))
    refused(held_by("guessed"))
    refused(lambda c: _change(c, "c2", "guessed"))

    command.downgrade(config, BEFORE)
    held, history = do(read)
    assert held == ("u1", "offered", "door"), "they keep the item"
    assert [tuple(row) for row in history] == [("default",)], "the history is not rewritten"
    refused(held_by("default"))
    command.upgrade(config, REVISION)


def test_the_checks_take_the_rule_and_go_back(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "walk.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{path}")
    get_settings.cache_clear()
    engine = create_engine(f"sqlite:///{path}")

    def do(work: Callable[[Any], Any]) -> Any:
        with engine.begin() as connection:
            return work(connection)

    try:
        _walk(f"sqlite:///{path}", do)
    finally:
        engine.dispose()
        get_settings.cache_clear()


@without_postgres
def test_the_checks_take_the_rule_and_go_back_on_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    asyncio.run(_prepare_postgres())
    url = _app_url(PG_URL)
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", url)
    get_settings.cache_clear()

    async def alone(work: Callable[[Any], Any]) -> Any:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                await connection.execute(text("SELECT set_config('app.current_orgs', '*', true)"))
                return await connection.run_sync(work)
        finally:
            await engine.dispose()

    try:
        _walk(url, lambda work: asyncio.run(alone(work)))
    finally:
        get_settings.cache_clear()
