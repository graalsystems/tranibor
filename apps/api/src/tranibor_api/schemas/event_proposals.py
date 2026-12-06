# SPDX-License-Identifier: Apache-2.0
"""A proposal an event rule made (S89-67, ADR 0267 §11): to start a project's workflow,
waiting for its person."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .base import Dto

EventProposalStatus = Literal["proposed", "confirmed", "refused", "expired"]


class EventProposalDto(Dto):
    id: str
    org: str
    project_slug: str
    workflow: str
    #: Names the rule, never the event's text.
    title: str
    #: What the rule's JSON pointers took from the event, and nothing else of it.
    fields: dict[str, Any]
    #: The event's own link in the vendor's product.
    permalink: str | None = None
    source: str
    #: `expired`: still proposed past its seven days; nothing to confirm.
    status: EventProposalStatus
    reason: str | None = None
    work_item_id: str | None = None
    work_item_key: str | None = None
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None = None


class EventProposalRefusal(Dto):
    reason: str = Field(min_length=1, max_length=500)
