# SPDX-License-Identifier: Apache-2.0
"""The bodies and the history of a work item's gestures of responsibility (ADR 0247 §4-§5, S89-76)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import ConfigDict, Field

from .base import Dto, PageMeta


class WorkItemOffer(Dto):
    """A hand-over or an assignment: to whom (an e-mail or a user id), and why."""

    to: str = Field(min_length=1, max_length=320)
    reason: str = Field(min_length=1, max_length=2000)


class WorkItemResponsibilityReason(Dto):
    """Why a work item is refused or released: optional for its holder."""

    reason: str | None = Field(default=None, min_length=1, max_length=2000)


class ResponsibilityPerson(Dto):
    user_id: str
    #: `None` when the caller does not see the person: their id is served, never another organisation's
    #: address.
    email: str | None
    display_name: str | None


class WorkItemResponsibilityChange(Dto):
    model_config = ConfigDict(extra="forbid", from_attributes=True, populate_by_name=True)

    id: str
    work_item_id: str
    from_: ResponsibilityPerson | None = Field(alias="from")
    to: ResponsibilityPerson | None
    state: Literal["offered", "accepted"] | None
    gesture: Literal[
        "birth", "claim", "handover", "assign", "accept", "refuse", "release", "default", "expire"
    ]
    source: (
        Literal["door", "claim", "handover", "assign", "tracker", "trigger", "launch", "event", "default"]
        | None
    )
    reason: str | None
    by: ResponsibilityPerson | None
    via: str
    at: datetime


class WorkItemResponsibilityPage(Dto):
    items: list[WorkItemResponsibilityChange]
    meta: PageMeta
