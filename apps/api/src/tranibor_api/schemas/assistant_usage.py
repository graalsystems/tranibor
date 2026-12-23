# SPDX-License-Identifier: Apache-2.0
"""Team totals of the assistants' discussions (ADR 0359): counts and cost, never a person."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .base import Dto

UsageDimension = Literal["group", "project"]


class AssistantUsageCell(Dto):
    #: `2026-12`, by the date of the turns (UTC).
    month: str
    #: The group's or the project's slug; `—` for no group or no project; empty on a month's total.
    key: str
    #: True when the cell is about fewer than `minimum_people` people, or would give away one that is:
    #: every figure is then null.
    withheld: bool = False
    #: Discussions that had a turn in the month and still exist.
    conversations: int | None = None
    turns: int | None = None
    #: How many people, never who.
    people: int | None = None
    cost_usd: float | None = None


class AssistantUsage(Dto):
    by: UsageDimension
    minimum_people: int
    rows: list[AssistantUsageCell] = Field(default_factory=list)
    totals: list[AssistantUsageCell] = Field(default_factory=list)
