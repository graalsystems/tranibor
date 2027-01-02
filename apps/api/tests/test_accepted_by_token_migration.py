"""An acceptance through the person's own token (S89-100, ADR 0405), up and down.

The history takes one the holder signed, and no one else's. Going back, the item is offered to them again, and
what a person accepted in their session is left alone. On SQLite and, when a PostgreSQL is there, as the
application role under forced row-level security.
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

BEFORE, REVISION = "8f2a6c41d9b7", "4e9b1c7d2a68"
SINCE = datetime(2026, 12, 31, 10, tzinfo=UTC)


def _world(connection: Any) -> None:
    _row(connection, "organizations", id="o1", slug="northwind", name="N", settings="{}")
    for id_, name in (("u1", "ada"), ("u2", "grace")):
        _row(connection, "users", id=id_, email=f"{name}@northwind.dev", display_name=name, is_service=False)
    _row(
        connection, "projects", id="p1", org_id="o1", slug="dev", name="Dev", config="{}", status="active",
        provision_state="{}",
    )  # fmt: skip
    for id_, state in (("w1", "offered"), ("w2", "accepted")):
        _row(
            connection, "work_items", id=id_, project_id="p1", tracker_key=id_, title="T", state="ready",
            paused=False, allowed_paths="[]", totals="{}", documents="{}", responsible_user_id="u1",
            responsible_state=state, responsible_source="door", responsible_since=SINCE,
        )  # fmt: skip


def _accepted(connection: Any, id_: str, by: str | None, *, via: str = "api_token") -> None:
    # The history has no creation date of its own: `at` is what it says.
    columns = {
        "id": id_,
        "work_item_id": "w1",
        "project_id": "p1",
        "to_user_id": "u1",
        "state": "accepted",
        "gesture": "accept",
        "source": "door",
        "via": via,
        "at": datetime(2027, 1, 4, tzinfo=UTC),
        **({"by_user_id": by} if by else {}),
    }
    names, values = ", ".join(columns), ", ".join(f":{name}" for name in columns)
    connection.execute(text(f"INSERT INTO work_item_responsibility ({names}) VALUES ({values})"), columns)


def _walk(url: str, do: Callable[[Callable[[Any], Any]], Any]) -> None:
    """`do` runs a function on one connection, in a transaction of its own."""

    def refused(write: Callable[[Any], Any]) -> None:
        with pytest.raises(IntegrityError):
            do(write)

    def held(connection: Any) -> list[tuple[Any, ...]]:
        rows = connection.execute(text("SELECT id, responsible_state FROM work_items ORDER BY id"))
        return [tuple(row) for row in rows]

    config = _config(url)
    command.upgrade(config, BEFORE)
    do(_world)
    do(lambda c: _accepted(c, "c0", "u1", via="cookie"))
    refused(lambda c: _accepted(c, "c1", "u1"))

    command.upgrade(config, REVISION)
    refused(lambda c: _accepted(c, "c2", "u2"))  # signed by someone else
    refused(lambda c: _accepted(c, "c3", None))
    refused(lambda c: _accepted(c, "c4", "u1", via="run"))
    do(lambda c: _accepted(c, "c5", "u1"))
    take = "UPDATE work_items SET responsible_by_token = true WHERE id = 'w1'"
    refused(lambda c: c.execute(text(take)))  # an offer was not accepted
    do(lambda c: c.execute(text(take.replace(" WHERE", ", responsible_state = 'accepted' WHERE"))))

    command.downgrade(config, BEFORE)
    assert do(held) == [("w1", "offered"), ("w2", "accepted")]
    refused(lambda c: _accepted(c, "c6", "u1"))
    command.upgrade(config, REVISION)
    do(lambda c: _accepted(c, "c7", "u1"))


def test_a_token_s_acceptance_comes_and_goes(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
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
def test_a_token_s_acceptance_comes_and_goes_on_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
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
