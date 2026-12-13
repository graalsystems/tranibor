# SPDX-License-Identifier: Apache-2.0
"""A person's order of notice channels, and the channels their organisation offers (ADR 0246 section 4)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from .base import Dto

NoticeChannelName = Literal["web_push", "teams", "slack", "email"]
ConnectorChannelName = Literal["teams", "slack", "email"]


class NoticeChannelOffer(Dto):
    """A channel the organisation offers, and what it still needs from the person."""

    channel: NoticeChannelName
    reach: Literal["ready", "link_account", "no_device"]


class NoticeChannels(Dto):
    org: str
    #: First to try first, among the channels offered; empty tells the person nothing outside the console.
    channels: list[NoticeChannelName]
    #: Every channel the organisation offers its members, in the default order.
    offered: list[NoticeChannelOffer]
    #: True while the person has written no order of their own.
    is_default: bool


class NoticeChannelsPut(Dto):
    org: str = Field(min_length=1, max_length=120)
    channels: list[NoticeChannelName] = Field(max_length=4)

    @field_validator("channels")
    @classmethod
    def _distinct(cls, value: list[NoticeChannelName]) -> list[NoticeChannelName]:
        if len(set(value)) != len(value):
            raise ValueError("a channel may be listed once")
        return value


class NoticeConnectorSetting(Dto):
    """One channel as the organisation's administrator reads it."""

    channel: ConnectorChannelName
    #: The connector that carries it; `None` when the channel is not offered.
    connector: str | None
    #: `off`: no connector named; `missing`: the one named no longer exists; `incomplete`: it lacks the secret
    #: it sends with. Only `ready` is offered to the members.
    state: Literal["off", "ready", "missing", "incomplete"]
    #: The type a connector of this channel has (`chat/teams`), and the organisation's connectors of it.
    connector_type: str
    choices: list[str]
    #: Whether a member can prove their account in the chat tool here; `None` for a channel that needs none.
    members_can_link: bool | None


class NoticeConnectors(Dto):
    org: str
    #: Web Push is the installation's: on where it holds a key, never the organisation's choice.
    web_push: bool
    channels: list[NoticeConnectorSetting]


class NoticeConnectorsPut(Dto):
    """The connector of each channel, whole: a channel left out or `null` is no longer offered."""

    teams: str | None = Field(default=None, min_length=1, max_length=63)
    slack: str | None = Field(default=None, min_length=1, max_length=63)
    email: str | None = Field(default=None, min_length=1, max_length=63)


class NoticeConnectorTest(Dto):
    #: `link_account`: the administrator has no proven account there; `not_installed`: Teams has not the bot
    #: installed for them; `failed`: the tool refused or is unreachable, said in `detail`.
    outcome: Literal["sent", "link_account", "not_installed", "failed"]
    detail: str | None = None
