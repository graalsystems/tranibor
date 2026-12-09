# SPDX-License-Identifier: Apache-2.0
"""The secrets a plugin server asks of each member (ADR 0278): what the routes say. Never a value."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from .base import Dto
from .projects import MemberSecretFieldSpec


class MemberSecretValue(Dto):
    """What the member types: sealed at rest, never returned."""

    value: str = Field(min_length=1, max_length=4096)


class MyConnectorSecretField(Dto):
    name: str
    title: str
    description: str | None = None
    #: Whether the caller has set it.
    set: bool
    updated_at: datetime | None = None


class MyConnectorSecret(Dto):
    org: str
    connector: str
    plugin: str | None = None
    fields: list[MyConnectorSecretField]


class MyConnectorSecretList(Dto):
    items: list[MyConnectorSecret]


class ConnectorMemberSecretSet(Dto):
    name: str
    updated_at: datetime


class ConnectorMemberSecretHolder(Dto):
    user_id: str
    email: str
    display_name: str | None = None
    fields: list[ConnectorMemberSecretSet]


class ConnectorMemberSecrets(Dto):
    connector: str
    fields: list[MemberSecretFieldSpec]
    members: list[ConnectorMemberSecretHolder]
