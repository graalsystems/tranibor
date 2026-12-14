# SPDX-License-Identifier: Apache-2.0
"""The contract of a project's and an organisation's notices (ADR 0294 sections 3, 4 and 8)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field
from tranibor_contracts.project import NoticeDestination, NoticeRouting, NoticeRule

from .base import Dto


class NoticeEventView(Dto):
    """An event a rule may name."""

    name: str
    label: str


class NoticePlaceConnector(Dto):
    """A connector of the organisation a destination may name."""

    connector: str
    connector_type: str
    label: str
    #: The JSON Schema of the destination's `target`.
    target_schema: dict[str, Any]
    #: `False` while it lacks the secret it sends with: a destination that names it is refused.
    ready: bool


class NoticeOptions(Dto):
    """What the rules of a project may name."""

    events: list[NoticeEventView]
    connectors: list[NoticePlaceConnector]
    #: The project declares no destination, and its own `notify` connector takes every event.
    own_connector: bool
    #: The project's webhooks that have their signing key: nothing leaves for another.
    signed_webhooks: list[str] = Field(default_factory=list)


class OrgNoticeRules(Dto):
    """Where the organisation's own events go, and what its rules may name."""

    destinations: list[NoticeDestination]
    rules: list[NoticeRule]
    events: list[NoticeEventView]
    connectors: list[NoticePlaceConnector]


class OrgNoticeRulesPut(NoticeRouting):
    """The whole of it: a destination or a rule left out is removed."""


class NoticeRecord(Dto):
    """A notice and what became of it. `line` is withheld while its work item is restricted."""

    id: str
    event: str
    #: Empty when no rule chose one (`unrouted`).
    destination: str
    title: str
    line: str
    url: str
    #: `moot`: the decision it asked for was taken first.
    status: Literal["queued", "sent", "moot", "undelivered", "unrouted"]
    attempts: int
    #: The last attempt's outcome and the class of its error, never a body.
    outcome: str | None
    error: str | None
    created_at: datetime
    closed_at: datetime | None


class NoticeRecordList(Dto):
    items: list[NoticeRecord]


class NoticeSigningKey(Dto):
    """Shown once, by the call that minted it."""

    key: str
    version: int


class NoticeDestinationTest(Dto):
    outcome: Literal["sent", "not_reachable", "failed"]
    detail: str | None = Field(default=None, description="why it did not leave; never a secret")
