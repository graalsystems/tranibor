# SPDX-License-Identifier: Apache-2.0
"""A member's space as its owner sees it, and what runs in their name (ADR 0348 §1 and §8, S105-07).

The shapes of `openapi.yaml`'s `MySpace` and `SpaceAutomation` (tag `spaces`, S105-01), field for field.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .base import Dto, PageMeta

#: `<kind>:<row id>`, unambiguous across kinds (the contract's `SpaceAutomationId`).
AUTOMATION_ID = r"^(recipe|task|event_rule):[A-Za-z0-9._-]{1,128}$"

SpaceAutomationKind = Literal["recipe", "task", "event_rule"]
SpaceAutomationState = Literal["active", "paused", "failing", "stopped"]
SpaceState = Literal["active", "frozen"]
RunOutcome = Literal["running", "succeeded", "failed", "stopped"]


class SpaceAutomationLastRun(Dto):
    at: datetime
    outcome: RunOutcome
    work_item_id: str | None = None


class SpaceAutomation(Dto):
    id: str = Field(pattern=AUTOMATION_ID)
    kind: SpaceAutomationKind
    title: str
    trigger: str
    last_run: SpaceAutomationLastRun | None = None
    next_run_at: datetime | None = None
    month_spent_usd: float = Field(default=0.0, ge=0)
    state: SpaceAutomationState
    state_detail: str | None = None
    open_path: str


class SpaceAutomationPage(Dto):
    items: list[SpaceAutomation] = Field(default_factory=list)
    meta: PageMeta = Field(default_factory=PageMeta)


class SpaceMonth(Dto):
    period: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    spent_usd: float = Field(ge=0)
    cap_usd: float | None = Field(default=None, ge=0)


class MySpaceCounts(Dto):
    discussions: int = Field(ge=0)
    automations_active: int = Field(ge=0)
    runs_open: int = Field(ge=0)
    waiting: int = Field(ge=0)


class SpaceNetwork(Dto):
    allow_domains: list[str] = Field(default_factory=list)
    deny_domains: list[str] = Field(default_factory=list)


class MySpacePolicy(Dto):
    may_spend: bool
    month_cap_usd: float | None = Field(default=None, ge=0)
    run_cap_usd: float | None = Field(default=None, ge=0)
    network: SpaceNetwork = Field(default_factory=SpaceNetwork)
    memory_enabled: bool
    personal_runner_allowed: bool
    lent_subscription_allowed: bool
    run_retention_days: int = Field(ge=1)
    discussion_retention_days: int | None = Field(default=None, ge=1)


class MySpace(Dto):
    id: str
    org: str
    created_at: datetime
    state: SpaceState
    month: SpaceMonth
    counts: MySpaceCounts
    policy: MySpacePolicy
