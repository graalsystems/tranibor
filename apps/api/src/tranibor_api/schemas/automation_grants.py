# SPDX-License-Identifier: Apache-2.0
"""An administrator grants a service connector's reads to named members' automations (ADR 0334 §10, S102-09):
the DTOs of `openapi.yaml`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .base import Dto

AutomationGrantState = Literal["live", "expired", "revoked"]
#: The most operations, members and groups one grant names.
MAX_GRANT_OPERATIONS = 32
MAX_GRANT_PRINCIPALS = 50


class AutomationGrantOperation(Dto):
    """One read operation granted, and the JSON Schema its arguments must also satisfy (ADR 0128), if any."""

    name: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any] | None = None


class AutomationGrantCreate(Dto):
    """What an administrator grants: a connector in its own identity, its read operations, members (by
    address) and/or groups, an expiry at most a year away, and why."""

    connector: str = Field(min_length=1, max_length=128)
    operations: list[AutomationGrantOperation] = Field(min_length=1, max_length=MAX_GRANT_OPERATIONS)
    members: list[str] = Field(default_factory=list, max_length=MAX_GRANT_PRINCIPALS)
    groups: list[str] = Field(default_factory=list, max_length=MAX_GRANT_PRINCIPALS)
    expires_at: datetime
    reason: str | None = Field(default=None, max_length=500)


class AutomationGrant(Dto):
    """One grant as the administrators' page shows it."""

    id: str
    connector: str
    operations: list[AutomationGrantOperation]
    #: The members granted, by address.
    members: list[str]
    groups: list[str]
    expires_at: datetime
    reason: str | None = None
    granted_by: str
    created_at: datetime
    revoked_at: datetime | None = None
    revoked_by: str | None = None
    state: AutomationGrantState


class GrantableOperation(Dto):
    """A read operation of a grantable connector, and the arguments its schema declares."""

    name: str
    description: str | None = None
    arguments: list[str] = Field(default_factory=list)


class GrantableConnector(Dto):
    """A connector that answers under its own identity only, never offered to Ask: its reads are grantable."""

    name: str
    title: str
    operations: list[GrantableOperation]


class AutomationGrantList(Dto):
    items: list[AutomationGrant]
    grantable: list[GrantableConnector]
    #: Whether the caller may grant and revoke (an organisation administrator).
    can_change: bool
