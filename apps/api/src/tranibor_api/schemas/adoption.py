# SPDX-License-Identifier: Apache-2.0
"""How the organisation's people use the platform, as totals only (`GET /orgs/{org}/adoption`).

A figure that is about fewer than `minimum_people` people is null: it is withheld, not zero."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from .base import Dto


class AdoptionPeriod(Dto):
    #: The first day of the period (UTC): a day, or the Monday of a week.
    start: date
    #: How many people did something in the period, never who.
    active: int | None = None


class AdoptionMonth(Dto):
    #: `2026-12` (UTC).
    month: str
    active: int | None = None
    #: Answers of assistants rated up, and down, in the month.
    rated_up: int | None = None
    rated_down: int | None = None
    #: Personal artifacts first made in the month.
    artifacts_made: int | None = None
    #: Artifacts written again on a later day than the one they were made: somebody came back to them.
    artifacts_revised: int | None = None
    #: Artifacts first read, in the month, by someone other than their owner.
    artifacts_read_by_others: int | None = None
    #: Agents someone other than their owner opened a discussion with.
    agents_used_by_others: int | None = None
    #: Steps people decided.
    decisions: int | None = None


class AdoptionCohort(Dto):
    #: The Monday of the week the people joined the organisation.
    week: date
    arrived: int | None = None
    #: How many of them did something 1, 2, 3 and 4 weeks later; only the weeks that have begun.
    returned: list[int | None] = Field(default_factory=list)


class Adoption(Dto):
    minimum_people: int
    #: The organisation's members, people only.
    members: int
    #: Members who did something at least once in the months shown.
    activated: int | None = None
    days: list[AdoptionPeriod] = Field(default_factory=list)
    weeks: list[AdoptionPeriod] = Field(default_factory=list)
    months: list[AdoptionMonth] = Field(default_factory=list)
    cohorts: list[AdoptionCohort] = Field(default_factory=list)
