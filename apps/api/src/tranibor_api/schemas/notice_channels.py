# SPDX-License-Identifier: Apache-2.0
"""A person's order of notice channels, and the channels their organisation offers (ADR 0246 section 4, ADR
0294 section 2): a channel is `web_push` or the name of one of the organisation's connectors."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator

from .base import Dto

ChannelName = Annotated[str, StringConstraints(min_length=1, max_length=64)]


def _distinct(value: list[str]) -> list[str]:
    if len(set(value)) != len(value):
        raise ValueError("a channel may be listed once")
    return value


class NoticeChannelOffer(Dto):
    """A channel the organisation offers, and what it still needs from the person."""

    channel: str
    #: What its type calls itself to a member ("Microsoft Teams"); `None` for Web Push.
    label: str | None
    reach: Literal["ready", "link_account", "no_device"]


class NoticeChannels(Dto):
    org: str
    #: First to try first, among the channels offered; empty tells the person nothing outside the console.
    channels: list[str]
    #: Every channel the organisation offers its members, in the organisation's order.
    offered: list[NoticeChannelOffer]
    #: True while the person has written no order of their own.
    is_default: bool


class NoticeChannelsPut(Dto):
    org: str = Field(min_length=1, max_length=120)
    channels: list[ChannelName] = Field(max_length=21)

    _once = field_validator("channels")(_distinct)


class NoticeConnectorSetting(Dto):
    """A connector the organisation offers its members, or could, as its administrator reads it."""

    connector: str
    #: `missing`: it no longer exists; `incomplete`: it lacks the secret it sends with. Only a `ready` one is
    #: offered to the members.
    state: Literal["ready", "missing", "incomplete"]
    #: `None` for a connector that no longer exists.
    connector_type: str | None
    label: str | None
    #: The type of the connector through which a member proves their account in the tool, and whether the
    #: organisation has one; `None` for a channel that needs no account.
    sign_in_type: str | None
    members_can_link: bool | None
    #: The file the administrator installs at the vendor, downloaded at `…/{connector}/package`; `None` when
    #: the type has none.
    package: str | None = None


class NoticeProvider(Dto):
    """A connector type of this installation that can tell a person (ADR 0294 section 1)."""

    connector_type: str
    label: str
    #: The secret it cannot send without; `None` when it may send without one.
    needs: str | None
    #: The fields of the type that play no part in a notice.
    elsewhere: list[str]
    #: `email`: to the address the member signs in with; `account`: to their own linked account.
    reaches: Literal["email", "account"]


class NoticeConnectors(Dto):
    org: str
    #: Web Push is the installation's: on where it holds a key, never the organisation's choice.
    web_push: bool
    #: What the members are offered, in the order a member with no order of their own is told.
    offered: list[NoticeConnectorSetting]
    #: The organisation's other connectors that can tell a person.
    available: list[NoticeConnectorSetting]
    providers: list[NoticeProvider]


class NoticeConnectorsPut(Dto):
    """The connectors offered, whole and in order: one left out is no longer offered."""

    connectors: list[ChannelName] = Field(max_length=20)

    _once = field_validator("connectors")(_distinct)


class NoticeConnectorTest(Dto):
    #: `link_account`: the administrator has no proven account there; `not_reachable`: the tool refuses them
    #: (the Teams bot is not installed for them); `failed`: it refused or is unreachable. `detail` says why.
    outcome: Literal["sent", "link_account", "not_reachable", "failed"]
    detail: str | None = None
