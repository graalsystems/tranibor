# SPDX-License-Identifier: Apache-2.0
"""The current month's usage as series (ADR 0383): what `GET /orgs/{org}/usage` says of the open month.

Counts per organisation, never a name. `/metrics` is recomputed every few seconds; these are month-long sums
that a dashboard reads by the hour, so they are read again only every `TTL_S`.
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from prometheus_client.core import GaugeMetricFamily
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

#: Seconds before the series are read from the database again.
TTL_S: Final = 600.0


@dataclass
class UsageSeries:
    """The values of one reading, keyed as their labels; the organisations by slug."""

    people: dict[str, float] = field(default_factory=dict)
    by_door: dict[tuple[str, str], float] = field(default_factory=dict)  # (organisation, door)
    peak: dict[str, float] = field(default_factory=dict)
    hours: dict[str, float] = field(default_factory=dict)


class _Kept:
    """The latest reading, and when it was made (monotonic)."""

    series: UsageSeries | None = None
    read_at: float = 0.0


def forget() -> None:
    """The next refresh reads the database again."""
    _Kept.series = None


async def usage_series(session: AsyncSession, now: datetime) -> UsageSeries:
    """The open month of every organisation, at most `TTL_S` old. The session is in the platform's scope."""
    if _Kept.series is not None and time.monotonic() - _Kept.read_at < TTL_S:
        return _Kept.series
    series = await _read(session, now)
    _Kept.series, _Kept.read_at = series, time.monotonic()
    return series


async def _read(session: AsyncSession, now: datetime) -> UsageSeries:
    from .db.models import Organization
    from .services.usage_activity import DOORS, month_of
    from .services.usage_months import agents_of, members_among, people_of, starts_at

    month = month_of(now)
    series = UsageSeries()
    organisations = await session.execute(select(Organization.id, Organization.slug))
    for org_id, slug in organisations.tuples().all():
        people = await people_of(session, org_id, month)
        doors = Counter(door for _, door, _ in people)
        agents, _ = await agents_of(session, org_id, starts_at(month), now)
        series.people[slug] = float(len(members_among(people)))
        series.by_door |= {(slug, door): float(doors[door]) for door in DOORS}
        series.peak[slug] = float(agents.peak)
        series.hours[slug] = agents.hours
    return series


def usage_families(s: UsageSeries) -> list[Any]:
    """The series, rendered from one reading."""
    families: list[Any] = []

    def gauge(name: str, doc: str, labels: list[str], values: dict[Any, float]) -> None:
        family = GaugeMetricFamily(name, doc, labels=labels)
        for key, value in values.items():
            family.add_metric(list(key) if isinstance(key, tuple) else [key], value)
        families.append(family)

    gauge(
        "tranibor_usage_active_people",
        "People active so far this UTC month, each once (ADR 0383)",
        ["org"],
        s.people,
    )
    gauge(
        "tranibor_usage_active_people_by_door",
        "People active so far this UTC month through each door (one person may be in several)",
        ["org", "door"],
        s.by_door,
    )
    gauge(
        "tranibor_usage_peak_agents",
        "The most agents that held a slot at the same instant so far this UTC month",
        ["org"],
        s.peak,
    )
    gauge(
        "tranibor_usage_agent_hours",
        "The hours agents held a slot so far this UTC month",
        ["org"],
        s.hours,
    )
    return families
