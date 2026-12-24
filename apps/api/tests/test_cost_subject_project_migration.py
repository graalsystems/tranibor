# SPDX-License-Identifier: Apache-2.0
"""The migration that adds `cost_ledger.subject_project_id` (S105-11, ADR 0348 §11) fills the lines booked
before it from their discussion's scope: the project it is about, or the work item's project. A discussion
about the organisation, about its own space or about a project gone since fills nothing, nor does a line
that names no discussion. The downgrade drops the column, and the upgrade replays."""

from __future__ import annotations

import pathlib
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text
from tranibor_api.config import get_settings

API = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "3e9b7a1d5c42"
AFTER = "d25f03454b93"


def _config(url: str) -> Config:
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def _insert(connection: Connection, table: str, **values: Any) -> None:
    """A row with these values; every other required column without a default gets a placeholder."""
    for column in connection.execute(text(f"PRAGMA table_info({table})")).mappings():
        name, kind = column["name"], str(column["type"]).upper()
        if name in values or not column["notnull"] or column["dflt_value"] is not None:
            continue
        if any(word in kind for word in ("INT", "FLOAT", "REAL", "NUMERIC", "BOOL")):
            values[name] = 0
        elif "DATE" in kind or "TIME" in kind:
            values[name] = "2026-12-01 12:00:00"
        elif "JSON" in kind:
            values[name] = "{}"
        else:
            values[name] = f"{table}-{name}"
    names = ", ".join(values)
    marks = ", ".join(f":{name}" for name in values)
    connection.execute(text(f"INSERT INTO {table} ({names}) VALUES ({marks})"), values)


def test_the_lines_of_a_discussion_about_a_project_are_filled_and_the_others_are_not(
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
            _insert(connection, "organizations", id="o", slug="northwind", name="Northwind")
            _insert(connection, "projects", id="team", org_id="o", slug="billing-api", name="Billing")
            _insert(connection, "users", id="ann", oidc_sub="dev|ann", email="ann@northwind.dev")
            _insert(
                connection, "projects", id="space", org_id="o", slug="ann", name="Ann", kind="personal",
                owner_user_id="ann",
            )  # fmt: skip
            _insert(connection, "work_items", id="wi", project_id="team", tracker_key="BIL-1", title="T")
            for session_id, kind, ref in (
                ("about-project", "project", "team"),
                ("about-item", "work_item", "wi"),
                ("about-everything", "organisation", None),
                ("about-own-space", "project", "space"),
                ("about-gone", "project", "deleted-since"),
            ):
                _insert(
                    connection, "agent_sessions", id=session_id, org_id="o", project_id="space",
                    scope_kind=kind, scope_ref=ref,
                )  # fmt: skip
                _insert(
                    connection,
                    "cost_ledger",
                    id=f"line-{session_id}",
                    project_id="space",
                    session_id=session_id,
                )
            _insert(connection, "cost_ledger", id="line-run", project_id="team", work_item_id="wi")
        command.upgrade(_config(url), AFTER)
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT id, subject_project_id FROM cost_ledger")).all()
            subjects = {str(row[0]): row[1] for row in rows}
        assert subjects == {
            "line-about-project": "team",
            "line-about-item": "team",
            "line-about-everything": None,
            "line-about-own-space": None,
            "line-about-gone": None,
            "line-run": None,
        }
        command.downgrade(_config(url), BEFORE)
        with engine.connect() as connection:
            columns = {
                c["name"] for c in connection.execute(text("PRAGMA table_info(cost_ledger)")).mappings()
            }
        assert "subject_project_id" not in columns
        command.upgrade(_config(url), "head")
    finally:
        get_settings.cache_clear()
