# SPDX-License-Identifier: Apache-2.0
"""The organisation's `chat` connector: what receives a chat tool's deliveries (ADR 0271 §4 and §5).

One type today, `slack`; Teams and Notion (S89-63) add theirs beside it. A `chat` connector is bound to ONE
instance, spelled as a link's is (`https://slack.com/<team_id>`), holds the vendor's signing secret as a
sealed secret and offers no operation to an agent. It is not the connector that proves an account
(`chat_account`, `chat_accounts.py`): that one signs a member in, this one hears the vendor.

`ChatDoor` is what the factory builds from the RESOLVED configuration: it verifies the bytes the door received
and normalises them, nothing else. What an event is addressed to, and what is done about it, is the API's.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from ..errors import ConfigurationError
from . import slack

ChatSource = Literal["slack"]
SOURCES: Final[tuple[ChatSource, ...]] = ("slack",)
#: The connector kind whose instances receive a chat tool's deliveries.
KIND: Final = "chat"
#: How a `slack` connector receives: Slack posts to the door (`events`), or the API opens a socket.
MODES: Final = ("events", "socket")
SLACK_HOST: Final = "slack.com"


def connector_type(source: str) -> str:
    """The connector type of a source: its own name (`slack`)."""
    return source


def source_of_type(type_name: str) -> ChatSource | None:
    return next((s for s in SOURCES if connector_type(s) == type_name), None)


def mode_of(config: Mapping[str, Any]) -> str:
    return str(config.get("mode") or "events")


def instance_of_config(source: str, config: Mapping[str, Any]) -> str:
    """The instance the connector is bound to, from its `team_id`."""
    team = str(config.get("team_id") or "").strip()
    if source == "slack":
        return slack.instance_of(team)
    raise ConfigurationError(f"unknown chat tool `{source}`: one of {', '.join(SOURCES)}")


def egress_of(source: str, config: Mapping[str, Any]) -> list[tuple[str, int]]:
    """The hosts the platform calls: Slack's API answers at `slack.com` (a notice, a socket)."""
    return [(SLACK_HOST, 443)]


def check_config(source: str, config: Mapping[str, Any]) -> None:
    """Saved only bound to one team and in a known mode."""
    team = config.get("team_id")
    if not isinstance(team, str) or not team.strip() or team != team.strip() or "/" in team:
        raise ConfigurationError("`team_id` is the Slack team id this connector is bound to (T0123...)")
    if mode_of(config) not in MODES:
        raise ConfigurationError(f"`mode` is one of {', '.join(MODES)}")


@dataclass(frozen=True, slots=True)
class ChatDoor:
    """A `chat` connector, built: verifies and normalises what the vendor delivered."""

    source: ChatSource
    instance: str
    mode: str
    signing_secret: str

    def receive(
        self, body: bytes, headers: Mapping[str, str], *, connector: str, now: float | None = None
    ) -> slack.SlackDelivery:
        """Raises `SlackRefusedError` for a delivery that is not to be trusted or not for this instance."""
        return slack.receive(
            body,
            headers,
            secret=self.signing_secret,
            connector=connector,
            instance=self.instance,
            now=now,
        )


def chat_door(source: str, config: Mapping[str, Any]) -> ChatDoor:
    """The door of one connector, from its RESOLVED configuration (`signing_secret` included)."""
    if source not in SOURCES:
        raise ConfigurationError(f"unknown chat tool `{source}`: one of {', '.join(SOURCES)}")
    check_config(source, config)
    return ChatDoor(
        source="slack",
        instance=instance_of_config(source, config),
        mode=mode_of(config),
        signing_secret=str(config.get("signing_secret") or ""),
    )


__all__ = [
    "KIND",
    "MODES",
    "SOURCES",
    "ChatDoor",
    "ChatSource",
    "chat_door",
    "check_config",
    "connector_type",
    "egress_of",
    "instance_of_config",
    "mode_of",
    "source_of_type",
]
