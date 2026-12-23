# SPDX-License-Identifier: Apache-2.0
"""A member's scheduled automation as the organisation's administrator sees it (S108-03, ADR 0356 §4): the
DTOs of `openapi.yaml`. None has a field for an artifact's name or title, its request, its script, a
parameter's value or a figure."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from .base import Dto, PageMeta
from .delegations import AutomationRead, ScheduleRefusedRead
from .person_artifacts import AutomationSuspension


class OrgAutomationOwner(Dto):
    id: str
    email: str
    display_name: str | None = None


class OrgAutomationWrites(Dto):
    connector: str
    operations: list[str]


class OrgAutomation(Dto):
    """Who, when, which operations, in what state."""

    id: str
    owner: OrgAutomationOwner
    cron: str
    timezone: str
    state: Literal["on", "off", "stopped", "suspended"]
    suspended: AutomationSuspension | None = None
    reads: list[AutomationRead] = Field(default_factory=list)
    refused_reads: list[ScheduleRefusedRead] = Field(default_factory=list)
    writes: list[OrgAutomationWrites] = Field(default_factory=list)
    agreement: Literal["not_needed", "none", "active", "expired", "suspended"]
    agreement_ends_at: datetime | None = None
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    last_run_state: Literal["running", "succeeded", "failed"] | None = None


class OrgAutomationPage(Dto):
    items: list[OrgAutomation]
    meta: PageMeta


class OrgAutomationSuspend(Dto):
    #: Told to its owner as written.
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
