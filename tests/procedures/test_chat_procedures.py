# SPDX-License-Identifier: Apache-2.0
"""The chat connectors' procedures say what a personal installation needs (S89-72, ADR 0267 §6, 0244 §10).

A personal installation publishes one loopback port: Slack's Events API cannot reach it, Socket Mode can, and
Teams and Notion reach it only through the relay hostname. A procedure that does not say so sends a person
to a dead end, so every chat procedure must have a "personal installation" bullet, and the Slack one must
carry the Socket Mode steps (its `app_token` is otherwise a field nobody can fill).
"""

from __future__ import annotations

import pytest
from tranibor_adapters.chat import connector as chat_door
from tranibor_core import procedures as core

CATALOGUE = core.load()
CHAT_ACCOUNT_PROVIDERS = ("slack-oidc", "entra-oidc", "notion-oidc")


def _targets() -> list[str]:
    return [f"connector:chat/{chat_door.connector_type(s)}" for s in chat_door.SOURCES] + [
        f"connector:chat_account/{p}" for p in CHAT_ACCOUNT_PROVIDERS
    ]


def _section(body: str, title: str) -> str:
    return body.split(f"## {title}", 1)[1].split("\n## ", 1)[0]


def test_every_chat_door_type_has_its_procedure() -> None:
    for source in chat_door.SOURCES:
        proc = CATALOGUE.for_target(f"connector:chat/{chat_door.connector_type(source)}")
        assert proc is not None, f"chat type `{source}` has no procedure"


@pytest.mark.parametrize("target", _targets())
def test_a_chat_procedure_says_what_a_personal_installation_needs(target: str) -> None:
    proc = CATALOGUE.for_target(target)
    assert proc is not None, target
    assert "personal installation" in _section(proc.body, "Before you start").lower(), proc.id


def test_the_slack_door_procedure_walks_socket_mode_through() -> None:
    body = CATALOGUE.procedures["connector.chat.slack"].body
    at = _section(body, "At Slack")
    assert "Socket Mode" in at and "connections:write" in at, "the app-level token is never explained"
    assert "`mode`" in _section(body, "In Tranibor") and "`app_token`" in _section(body, "In Tranibor")
    assert "connections:write" in _section(body, "Permissions")
    fails = _section(body, "When it fails")
    assert "webhooks-reachable" in body and "relay" in body.lower()
    bullets = [line for line in fails.splitlines() if line.startswith("- ")]
    hears_nothing = [b for b in bullets if b.startswith("- `socket` mode hears nothing")]
    assert len(hears_nothing) == 1, "the 'socket hears nothing' failure has no bullet of its own"
    gone = _section(body, "When it fails").split("- `socket` mode hears nothing", 1)[1].split("\n- ", 1)[0]
    for claim in ("app_token", "connections:write", "invalid_auth", "missing_scope", "ten minutes"):
        assert claim in gone.replace("\n  ", " "), claim
