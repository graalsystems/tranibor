# SPDX-License-Identifier: Apache-2.0
"""Accepting in advance the work items given to oneself (ADR 0404): what the routes say."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from ..db.models.standing_acceptances import STANDING_DAYS, STANDING_ITEMS
from .base import Dto

Openers = Literal["mine", "maintainers", "members"]


class StandingAcceptanceRequest(Dto):
    """What the person agrees to."""

    #: A project they are a maintainer of; absent: every one of them, those of tomorrow included.
    project: str | None = Field(default=None, min_length=1, max_length=63)
    openers: Openers = "maintainers"
    max_open: int = Field(default=10, ge=1, le=STANDING_ITEMS)
    days: int = Field(default=STANDING_DAYS, ge=1, le=STANDING_DAYS)


class StandingAcceptanceDto(Dto):
    id: str
    #: The project's slug; null: every project the person is a maintainer of.
    project: str | None
    openers: Openers
    max_open: int
    given_at: datetime
    expires_at: datetime
    #: Why it accepts nothing any more; null while it is in force.
    ended: Literal["expired", "not_a_maintainer"] | None


class StandingAcceptanceProject(Dto):
    """A project the person may agree for, and the widest choice its settings admit."""

    slug: str
    name: str
    admits: Literal["none", "mine", "maintainers", "members"]


class StandingAcceptanceList(Dto):
    items: list[StandingAcceptanceDto]
    projects: list[StandingAcceptanceProject]
    #: How many open work items the person holds through an agreement, in the organisation.
    open_items: int
