# SPDX-License-Identifier: Apache-2.0
"""The cost report counts UTC days, whatever the zone of the API's process or of the database session.

A naive bound is read by the PostgreSQL driver in the process's own zone, and `date(timestamptz)` in the
session's: a report asked away from UTC left out, or added, hours at each end. SQLite keeps the UTC wall clock
and drops the zone, so there the bounds are what proves it; the CI's PostgreSQL job plays the rows.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text

DAY = date(2026, 3, 10)


@pytest.fixture(params=["America/New_York", "Europe/Paris"])
def process_zone(request: pytest.FixtureRequest) -> Iterator[str]:
    before = os.environ.get("TZ")
    os.environ["TZ"] = request.param
    time.tzset()
    try:
        yield str(request.param)
    finally:
        if before is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = before
        time.tzset()


async def _spend_around_the_day(project_id: str) -> None:
    """One line on each side of the two midnights that bound DAY."""
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    start = datetime.combine(DAY, datetime.min.time(), UTC)
    tick = timedelta(microseconds=1)
    async with session_scope(orgs="*") as session:
        for ts in (start - tick, start, start + timedelta(days=1) - tick, start + timedelta(days=1)):
            session.add(CostLedger(project_id=project_id, kind="model", model="m", cost_usd=1, ts=ts))


def test_the_bounds_of_a_period_are_utc_midnights(process_zone: str) -> None:
    from tranibor_api.routers.costs import _period

    since, _, until = _period(DAY, DAY)

    assert since.right.value == datetime(2026, 3, 10, tzinfo=UTC)
    assert until.right.value == datetime(2026, 3, 10, 23, 59, 59, 999999, tzinfo=UTC)


async def test_a_day_s_report_holds_that_utc_day_and_no_other(
    client: AsyncClient, project: dict[str, Any], process_zone: str
) -> None:
    await _spend_around_the_day(project["id"])

    report = await client.get(
        f"/api/v1/projects/{project['id']}/costs",
        params={"since": DAY.isoformat(), "until": DAY.isoformat()},
    )

    assert report.status_code == 200, report.text
    assert [(r["key"], r["runs"]) for r in report.json()["rows"]] == [("2026-03-10", 2)]


async def test_the_days_are_utc_days_whatever_the_database_session_s_zone(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers.costs import _report

    await _spend_around_the_day(project["id"])
    async with session_scope(orgs="*") as session:
        if session.get_bind().dialect.name == "postgresql":
            await session.execute(text("SET LOCAL TIME ZONE 'Pacific/Kiritimati'"))  # UTC+14
        report = await _report(session, where=[CostLedger.project_id == project["id"]], group_by="day")

    assert [(r.key, r.runs) for r in report.rows] == [("2026-03-09", 1), ("2026-03-10", 2), ("2026-03-11", 1)]
