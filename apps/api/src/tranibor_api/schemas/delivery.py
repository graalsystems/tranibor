# SPDX-License-Identifier: Apache-2.0
"""Findings."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from .base import Dto, PageMeta


class FindingDto(Dto):
    id: str
    project_slug: str
    origin_work_item_key: str | None = None
    origin_run_id: str | None = None
    title: str
    type: str
    #: The title the finding's workflow gives its type (ADR 0217); `None` for a core or plugin type.
    type_title: str | None = None
    severity: str
    evidence: str
    suggested_fix: str | None = None
    estimate: str | None = None
    status: str
    created_work_item_key: str | None = None
    duplicate_of: str | None = None
    occurrences: int = 1
    relevant: bool | None = None
    created_at: datetime
    #: True for a finding a demonstration history import wrote (ADR 0216).
    imported: bool = False


class FindingPage(Dto):
    items: list[FindingDto]
    meta: PageMeta


class FindingAction(Dto):
    action: Literal[
        "create_ticket", "mark_duplicate", "dismiss", "agent_ready", "mark_relevant", "mark_false_positive"
    ]
    duplicate_of: str | None = None
    reason: str | None = None


class FindingAck(Dto):
    accepted: bool
    finding_id: str | None = None
    remaining: int = 0
