# SPDX-License-Identifier: Apache-2.0
"""An organisation's usage, month by month (ADR 0383): counts and sums, never a name."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from .base import Dto
from .measures import HealthOrigins

UsageMonthState = Literal["unknown", "open", "closing", "closed"]


class UsageDoors(Dto):
    """How many people were active through each door. One person at two doors is in both."""

    console: int = 0
    embed: int = 0
    cli: int = 0
    editor: int = 0
    code_session: int = 0
    api: int = 0
    mcp: int = 0
    app: int = 0


class UsageDepartment(Dto):
    #: As the identity provider names it; `None` for the people it names none for.
    department: str | None
    people: int


class UsageDepartments(Dto):
    """The active people per department, for the groups of at least `minimum`; the smaller ones are `other`,
    withheld when together they are still under it."""

    minimum: int
    shown: list[UsageDepartment] = Field(default_factory=list)
    other: int | None = None
    other_withheld: bool = False


class UsageWork(Dto):
    """How the work items that ended in the month ended, by origin (ADR 0347's definitions)."""

    delivered: HealthOrigins = Field(default_factory=HealthOrigins)
    declined: HealthOrigins = Field(default_factory=HealthOrigins)
    cancelled: HealthOrigins = Field(default_factory=HealthOrigins)


class UsageFigures(Dto):
    """One month's figures: what `usage_months.figures` keeps once the month is closed."""

    active_people: int = 0
    active_by_door: UsageDoors = Field(default_factory=UsageDoors)
    departments: UsageDepartments
    peak_agents: int = 0
    peak_agents_at: datetime | None = None
    agent_hours: float = 0.0
    resumed_runs: int = 0
    work: UsageWork = Field(default_factory=UsageWork)
    spend_usd: float = 0.0
    #: The people of installed apps who came in the month, apart from `active_people` (S112-47), and the
    #: installed apps (S112-67); absent in a month closed before they were counted.
    app_people: int | None = Field(default=None, exclude_if=lambda value: value is None)
    installed_apps: int | None = Field(default=None, exclude_if=lambda value: value is None)


class UsageMonth(Dto):
    month: str
    start: date
    end: date
    state: UsageMonthState
    recorded_from: datetime | None = None
    people_partial: bool = False
    closed_at: datetime | None = None
    figures: UsageFigures | None = None


class UsageReport(Dto):
    org: str
    name: str
    read_at: datetime
    months: list[UsageMonth]


class PlatformUsage(Dto):
    read_at: datetime
    organisations: list[UsageReport]
