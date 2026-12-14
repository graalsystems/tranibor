"""ADR 0246's channel words become the connectors that carried them, and back (S94-02, ADR 0294 §2)."""

from __future__ import annotations

import json
import pathlib
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from tranibor_api.config import get_settings

API = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "a4c8e2f61b57"
AFTER = "b7e3c95d1a24"
NAMED = {"teams": "bot", "slack": None, "email": "relay"}
NOW = "created_at, updated_at) VALUES"
STAMPS = "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"


def _config(url: str) -> Config:
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def _seed(run: Any) -> None:
    for org, settings in (("o1", {"notice_connectors": NAMED, "kept": 1}), ("o2", {})):
        run(
            f"INSERT INTO organizations (id, slug, name, settings, {NOW} (:id, :id, :id, :settings, {STAMPS}",
            id=org,
            settings=json.dumps(settings),
        )
    for name, kind, type_ in (("bot", "chat", "teams"), ("relay", "notify", "email")):
        run(
            "INSERT INTO org_connectors (id, org_id, name, kind, type, config, status, "
            f"{NOW} (:name, 'o1', :name, :kind, :type, '{{}}', 'ok', {STAMPS}",
            name=name,
            kind=kind,
            type=type_,
        )
    orders = {
        "u1": ("o1", ["email", "web_push", "teams"]),
        "u2": ("o1", ["slack"]),
        "u3": ("o1", []),
        "u4": ("o2", ["web_push", "email"]),
    }
    for user, (org, channels) in orders.items():
        run(
            f"INSERT INTO users (id, email, display_name, is_service, {NOW} "
            f"(:id, :email, :id, false, {STAMPS}",
            id=user,
            email=f"{user}@a.test",
        )
        run(
            f"INSERT INTO notice_channels (id, org_id, user_id, channels, {NOW} "
            f"(:user, :org, :user, :channels, {STAMPS}",
            user=user,
            org=org,
            channels=json.dumps(channels),
        )
    for row, status, channel, index in (("n1", "sent", "email", 1), ("n2", "queued", None, 2)):
        run(
            "INSERT INTO personal_notices (id, org_id, user_id, kind, reference, payload, status, channel, "
            f"channel_index, attempts, next_attempt_at, outcomes, {NOW} (:id, 'o1', 'u1', 'human_step', :id, "
            f"'{{}}', :status, :channel, :index, 3, CURRENT_TIMESTAMP, '[]', {STAMPS}",
            id=row,
            status=status,
            channel=channel,
            index=index,
        )


def _state(connection: Any) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    def value(raw: Any) -> Any:
        return json.loads(raw) if isinstance(raw, str) else raw

    settings = connection.execute(text("SELECT id, settings FROM organizations")).all()
    orders = connection.execute(text("SELECT id, channels FROM notice_channels")).all()
    notices = connection.execute(text("SELECT id, channel, channel_index, attempts FROM personal_notices"))
    return (
        {row[0]: value(row[1]) for row in settings},
        {row[0]: value(row[1]) for row in orders},
        {row[0]: tuple(row[1:]) for row in notices.all()},
    )


def test_the_words_become_the_connectors_and_back(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "migrated.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    url = f"sqlite:///{database}"
    try:
        _replay(url)
    finally:
        get_settings.cache_clear()


def _replay(url: str) -> None:
    command.upgrade(_config(url), BEFORE)
    engine = create_engine(url)
    with engine.begin() as connection:
        _seed(lambda sql, **values: connection.execute(text(sql), values))
    command.upgrade(_config(url), AFTER)
    with engine.connect() as connection:
        settings, orders, notices = _state(connection)
    assert settings == {"o1": {"notice_connectors": ["bot", "relay"], "kept": 1}, "o2": {}}
    # u2 wanted Slack alone, which nothing carried: no order, not "tell me nowhere", which is u3's own choice.
    assert orders == {"u1": ["relay", "web_push", "bot"], "u3": [], "u4": ["web_push"]}
    assert notices["n2"] == (None, 0, 0), "a queued notice starts its channels again"

    with engine.begin() as connection:
        name = "a-connector-with-a-name-longer-than-sixteen"
        connection.execute(text("UPDATE org_connectors SET name = :n WHERE id = 'relay'"), {"n": name})
        connection.execute(text("UPDATE personal_notices SET channel = :n WHERE id = 'n1'"), {"n": name})
        connection.execute(
            text("UPDATE organizations SET settings = :s WHERE id = 'o1'"),
            {"s": json.dumps({"notice_connectors": [name, "bot", "pager"], "kept": 1})},
        )
        connection.execute(
            text("UPDATE notice_channels SET channels = :c WHERE id = 'u1'"),
            {"c": json.dumps(["pager", name, "web_push"])},
        )
    command.downgrade(_config(url), BEFORE)
    with engine.connect() as connection:
        settings, orders, notices = _state(connection)
    assert settings["o1"] == {"notice_connectors": {"email": name, "teams": "bot"}, "kept": 1}
    assert orders == {"u1": ["email", "web_push"], "u3": [], "u4": ["web_push"]}
    assert notices["n1"][0] == "email"
    command.upgrade(_config(url), "head")
    engine.dispose()
