# SPDX-License-Identifier: Apache-2.0
"""The organisation's `chat` connector (S89-64, ADR 0273 §4 and §5): saved only bound to one team, built
into a door that verifies with the sealed signing secret and nothing else."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest
from tranibor_adapters.chat.connector import chat_door, check_config, instance_of_config
from tranibor_adapters.chat.slack import SlackRefusedError
from tranibor_adapters.errors import ConfigurationError
from tranibor_adapters.registry import spec_of

SECRET = "8f742231b10e8888abcd99yyyzzz85a5"  # Slack's documentation example, not a credential


def _signed(body: bytes) -> dict[str, str]:
    stamp = str(int(time.time()))
    digest = hmac.new(SECRET.encode(), b"v0:" + stamp.encode() + b":" + body, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": stamp, "X-Slack-Signature": f"v0={digest}"}


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"team_id": ""},
        {"team_id": " T0 "},
        {"team_id": "T0/evil"},
        {"team_id": 7},
        {"team_id": "T0", "mode": "poll"},
    ],
)
def test_a_chat_connector_is_saved_only_bound_to_one_team_and_a_known_mode(config: dict[str, object]) -> None:
    with pytest.raises(ConfigurationError):
        check_config("slack", config)


def test_the_instance_is_the_one_a_link_has() -> None:
    assert instance_of_config("slack", {"team_id": "T0NORTH"}) == "https://slack.com/T0NORTH"


def test_the_type_offers_no_operation_and_seals_its_tokens() -> None:
    spec = spec_of("chat", "slack")
    assert spec is not None and spec.operations == ()
    assert set(spec.secret_fields) == {"signing_secret", "bot_token", "app_token"}


def test_a_door_without_a_signing_secret_accepts_nothing() -> None:
    door = chat_door("slack", {"team_id": "T0NORTH"})
    body = json.dumps({"type": "url_verification", "challenge": "c"}).encode()
    with pytest.raises(ConfigurationError):
        door.receive(body, _signed(body), connector="slack-main")


def test_a_door_verifies_with_its_secret_and_answers_for_its_own_team_only() -> None:
    door = chat_door("slack", {"team_id": "T0NORTH", "signing_secret": SECRET})
    challenge = json.dumps({"type": "url_verification", "challenge": "c"}).encode()
    assert door.receive(challenge, _signed(challenge), connector="slack-main").challenge == "c"
    other = json.dumps({"type": "event_callback", "team_id": "T0ELSE", "event_id": "E", "event": {}}).encode()
    with pytest.raises(SlackRefusedError):
        door.receive(other, _signed(other), connector="slack-main")
