"""The rules a connector's registration wrote for the API only also open their host to the workers (#2835):
a job step calls the connector under the workers' family. Rules of any other origin are left alone."""

from __future__ import annotations

import json
import pathlib

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from tranibor_api.config import get_settings

API = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "2e458ee28b14"
AFTER = "9ee67785d31d"


def _config(url: str) -> Config:
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def _rule(connection: object, rule_id: str, host: str, origin: str, used_by: list[str], status: str) -> None:
    connection.execute(  # type: ignore[attr-defined]
        text(
            "INSERT INTO org_egress_rules (id, org_id, host, ports, used_by, status, reason, origin, "
            "created_at, updated_at) VALUES (:id, 'o1', :host, '[443]', :used_by, :status, 'r', :origin, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ),
        {"id": rule_id, "host": host, "used_by": json.dumps(used_by), "status": status, "origin": origin},
    )


def test_connector_rules_gain_the_workers_and_nothing_else_moves(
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
            connection.execute(
                text(
                    "INSERT INTO organizations (id, slug, name, settings, created_at, updated_at) "
                    "VALUES ('o1', 'northwind', 'N', '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            _rule(connection, "r1", "mcp.x.test", "org-connector:compute", ["api"], "allowed")
            _rule(connection, "r2", "identity.x.test", "org-connector:compute", ["api"], "allowed")
            _rule(connection, "r3", "catalogue.x.test", "mcp-catalogue:notion@1.0.0", ["api"], "requested")
            _rule(connection, "r4", "runs.x.test", "org-connector:runs", ["runners", "api"], "allowed")
            _rule(connection, "r5", "both.x.test", "org-connector:both", ["api", "workers"], "allowed")
            _rule(connection, "r6", "gone.x.test", "org-connector:gone", ["api"], "revoked")
            _rule(connection, "r7", "manual.x.test", "manual", ["api"], "allowed")
            _rule(connection, "r8", "probe.x.test", "mcp-server:https://probe.x.test/mcp", ["api"], "allowed")
        command.upgrade(_config(url), AFTER)
        with engine.connect() as connection:
            rows = dict(connection.execute(text("SELECT id, used_by FROM org_egress_rules")).tuples().all())
        command.downgrade(_config(url), BEFORE)
        with engine.connect() as connection:
            kept = dict(connection.execute(text("SELECT id, used_by FROM org_egress_rules")).tuples().all())
        command.upgrade(_config(url), "head")
    finally:
        get_settings.cache_clear()

    families = {rule_id: json.loads(used_by) for rule_id, used_by in rows.items()}
    assert families == {
        # the gate's two origins, live: the workers join, in the families' order
        "r1": ["api", "workers"],
        "r2": ["api", "workers"],
        "r3": ["api", "workers"],
        "r4": ["api", "workers", "runners"],
        # already there: unchanged
        "r5": ["api", "workers"],
        # not live, or written by another gate: unchanged
        "r6": ["api"],
        "r7": ["api"],
        "r8": ["api"],
    }
    assert kept == rows, "the downgrade narrows nothing back"
