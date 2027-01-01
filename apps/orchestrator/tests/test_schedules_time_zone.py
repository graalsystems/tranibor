"""A schedule's cron is read in its time zone (S112-28); without one, in UTC as before."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from tranibor_contracts import ScheduleConfig
from tranibor_orchestrator.activities import schedules
from tranibor_orchestrator.activities.schedules import cron_due, last_missed, window_start

from .conftest import Fixture

PARIS = "Europe/Paris"
MINUTE = timedelta(minutes=1)


def _utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)  # type: ignore[misc]


def _fired(cron: str, zone: str | None, first: datetime, last: datetime, step: int = 60) -> list[datetime]:
    """The windows the passes between `first` and `last` find, one pass every `step` minutes."""
    found: set[datetime] = set()
    now = first
    while now <= last:
        if (start := window_start(cron, now, zone)) is not None:
            found.add(start)
        now += timedelta(minutes=step)
    return sorted(found)


def _local(instants: list[datetime], zone: str) -> list[str]:
    return [f"{i.astimezone(ZoneInfo(zone)):%m-%d %H:%M}" for i in instants]


# -- the days that matter ------------------------------------------------------------------------------------


def _span(first: date, days: int) -> list[date]:
    return [first + timedelta(days=n) for n in range(days)]


def _changes(zone: str, year: int) -> list[date]:
    """The local dates of `year` on which `zone` changes its offset."""
    where = ZoneInfo(zone)
    offsets = {
        d: datetime(d.year, d.month, d.day, tzinfo=where).utcoffset() for d in _span(date(year, 1, 1), 366)
    }
    return [
        d - timedelta(days=1)
        for d in offsets
        if d.month + d.day > 2 and offsets[d] != offsets[d - timedelta(days=1)]
    ]


def _blocks(zone: str) -> list[list[date]]:
    """The days of 2027 worth looking at in `zone`: three around each change of time (where the rules differ),
    the turn of the year and of February (where day and month fields roll over) and one ordinary week (every
    day of week, nothing special). The other days repeat that week."""
    around = [_span(change - timedelta(days=1), 3) for change in _changes(zone, 2027)]
    assert len(around) == 2, (zone, around)
    return [*around, _span(date(2026, 12, 30), 4), _span(date(2027, 2, 27), 4), _span(date(2027, 6, 7), 7)]


# -- the same instants as a reference written from the rules -------------------------------------------------


def _reference(cron: str, zone: str, days: list[date], *, elapsed: bool = False) -> list[datetime]:
    """Every firing of the local `days` from the rules alone. A time of day: the first instant it is shown,
    or the first after it when the clock jumps over it. `elapsed` (an every-hour cron): each instant it is
    shown."""
    where = ZoneInfo(zone)

    def shown(instant: datetime) -> datetime:
        return instant.astimezone(where).replace(tzinfo=None)

    found: set[datetime] = set()
    for day in days:
        for minute in range(24 * 60):
            wall = datetime(day.year, day.month, day.day) + minute * MINUTE
            if not cron_due(cron, wall):
                continue
            both = [wall.replace(tzinfo=where, fold=fold).astimezone(UTC) for fold in (0, 1)]
            instants = sorted({instant for instant in both if shown(instant) == wall})
            if elapsed:
                found.update(instants)
            elif instants:
                found.add(instants[0])
            else:
                instant = min(both)
                while shown(instant) < wall:
                    instant += MINUTE
                found.add(instant)
    return sorted(found)


ZONES = [PARIS, "Australia/Lord_Howe", "America/Santiago", "America/Nuuk"]


@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("cron", ["30 2 * * *", "15,45 1,23 * * *", "0 0 * * *"])
def test_the_days_that_matter_fire_as_the_rules_say(zone: str, cron: str) -> None:
    for days in _blocks(zone):
        expected = _reference(cron, zone, days)
        # Two passes an hour: a pass finds the latest window only.
        found = _fired(cron, zone, expected[0], expected[-1] + timedelta(minutes=29), step=29)

        assert found == expected, days


@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("cron", ["30 2 * * *", "30 23 * * sat", "0 0 1 * *"])
def test_the_missed_window_in_a_zone_is_the_one_that_would_have_fired(zone: str, cron: str) -> None:
    if cron.endswith("* * *"):
        blocks = _blocks(zone)
    else:  # weekly and monthly: all their days of the year, so that the walk back crosses the days between
        year = _span(date(2027, 1, 1), 365)
        blocks = [
            [
                d
                for d in year
                if cron_due(f"* * {cron.split(maxsplit=2)[2]}", datetime(d.year, d.month, d.day))
            ]
        ]

    for days in blocks:
        expected = _reference(cron, zone, days)
        for served, due in itertools.pairwise(expected):
            assert last_missed(cron, served, due + timedelta(minutes=61), zone) == due, (served, due)
            # Later the same day the latest one is still that one.
            assert last_missed(cron, served, due + timedelta(hours=7), zone) == due, (served, due)


# -- the cases of the brief ----------------------------------------------------------------------------------


@pytest.mark.parametrize("zone", [PARIS, "Australia/Sydney", "Australia/Lord_Howe"])
def test_half_past_seven_in_paris_all_year(zone: str) -> None:
    where = ZoneInfo(zone)
    utc_hours = set()
    for day in _span(date(2026, 1, 1), 365):  # one pass a day, ten minutes after
        now = datetime(day.year, day.month, day.day, 7, 40, tzinfo=where)
        start = window_start("30 7 * * *", now, zone)
        assert start is not None, day
        assert f"{start.astimezone(where):%Y-%m-%d %H:%M}" == f"{day} 07:30"
        utc_hours.add(start.time())
    assert len(utc_hours) == 2, "the UTC hour moves with daylight saving time"


@pytest.mark.parametrize(
    ("zone", "cron", "around", "runs"),
    [
        (PARIS, "30 2 * * *", _utc(2027, 3, 28), ["03-27 02:30", "03-28 03:00", "03-29 02:30"]),
        # 02:00 to 02:30 does not exist there.
        (
            "Australia/Lord_Howe",
            "15 2 * * *",
            _utc(2026, 10, 3),
            ["10-03 02:15", "10-04 02:30", "10-05 02:15"],
        ),
        # Saturday 23:00 to Sunday 00:00 does not exist there: Saturday's window runs on Sunday.
        ("America/Nuuk", "30 23 * * sat", _utc(2027, 3, 28), ["03-28 00:00"]),
    ],
)
def test_the_missing_hour(zone: str, cron: str, around: datetime, runs: list[str]) -> None:
    day = timedelta(days=1)

    found = _fired(cron, zone, around - day, around + day + timedelta(hours=16), step=13)

    assert _local(found, zone) == runs


@pytest.mark.parametrize(
    ("zone", "cron", "first", "instant"),
    [
        # 02:30 happens at 00:30 and again at 01:30 UTC.
        (PARIS, "30 2 * * *", _utc(2026, 10, 24, 20), _utc(2026, 10, 25, 0, 30)),
        # 02:00 goes back to 01:30: 01:45 happens at 14:45 and again at 15:15 UTC.
        ("Australia/Lord_Howe", "45 1 * * *", _utc(2027, 4, 3, 10), _utc(2027, 4, 3, 14, 45)),
    ],
)
def test_the_repeated_hour_runs_once(zone: str, cron: str, first: datetime, instant: datetime) -> None:
    assert _fired(cron, zone, first, first + timedelta(hours=10), step=7) == [instant]
    assert last_missed(cron, instant, instant + timedelta(hours=10), zone) is None


# -- every hour is a cadence: it follows elapsed time --------------------------------------------------------


@pytest.mark.parametrize("cron", ["*/5 * * * *", "30 * * * *"])
@pytest.mark.parametrize(
    ("zone", "change"),
    [
        (PARIS, _utc(2027, 3, 28, 1)),
        (PARIS, _utc(2026, 10, 25, 1)),
        ("Australia/Lord_Howe", _utc(2026, 10, 3, 15, 30)),
        ("Australia/Lord_Howe", _utc(2027, 4, 3, 15)),
    ],
)
def test_an_every_hour_cron_never_pauses(cron: str, zone: str, change: datetime) -> None:
    first, last = change - timedelta(hours=3), change + timedelta(hours=3)
    days = sorted({(change + timedelta(hours=h)).astimezone(ZoneInfo(zone)).date() for h in (-6, 0, 6)})

    found = [i for i in _fired(cron, zone, first, last, step=4) if first <= i <= last]

    assert found == [i for i in _reference(cron, zone, days, elapsed=True) if first <= i <= last]
    keys = [schedules.schedule_key("P", "often", i) for i in found]
    assert len(set(keys)) == len(found), "one key per window, the two passes of an hour included"
    spacings = {(b - a) // MINUTE for a, b in itertools.pairwise(found)}
    if cron.startswith("*/5"):
        assert spacings == {5}
    elif zone == PARIS:
        assert spacings == {60}
    else:  # the clock moves by half an hour there, so `:30` comes back after 30 minutes, once
        assert spacings == {30, 60}
    for served, due in itertools.pairwise(found):
        assert last_missed(cron, served, due + timedelta(minutes=61), zone) is not None
        assert last_missed(cron, served, served + timedelta(minutes=61), zone) is None
    assert last_missed(cron, found[0], found[-1] + timedelta(minutes=61), zone) == found[-1]


@pytest.mark.parametrize(
    ("hours", "twice"),
    [("*", True), ("*/1", True), ("0-23", True), ("0-11,12-23", True), ("*/2", False), ("0-22", False)],
)
def test_every_hour_is_decided_on_the_hours_matched(hours: str, twice: bool) -> None:
    # 02:30 in Paris on 2026-10-25 is 00:30 UTC, then 01:30 UTC.
    again = window_start(f"30 {hours} * * *", _utc(2026, 10, 25, 1, 30), PARIS)

    assert (again == _utc(2026, 10, 25, 1, 30)) is twice, again


# -- without a zone, nothing moves ---------------------------------------------------------------------------


def _window_start_before(cron: str, now: datetime) -> datetime | None:
    """`window_start` as it was before S112-28."""
    minute = now.astimezone(UTC).replace(second=0, microsecond=0)
    for back in range(61):
        candidate = minute - timedelta(minutes=back)
        if cron_due(cron, candidate):
            return candidate
    return None


def _last_missed_before(cron: str, served: datetime, now: datetime) -> datetime | None:
    """`last_missed` as it was before S112-28."""
    newest = now.astimezone(UTC).replace(second=0, microsecond=0) - timedelta(minutes=61)
    oldest = max(served, newest - timedelta(days=35))
    day = " ".join(["*", "*", *cron.split()[2:]])
    candidate = newest
    while candidate > oldest:
        if not cron_due(day, candidate):
            candidate = candidate.replace(hour=0, minute=0) - MINUTE
            continue
        if cron_due(cron, candidate):
            return candidate
        candidate -= MINUTE
    return None


#: The days of 2026 compared: around the changes of time of Europe, America and the south (a zone that crept
#: in from the machine would show there), the turns of the year, of months the day and month fields tell apart
#: (1st, 15th, 28th to 31st, even months), and one ordinary week. The other days repeat that week.
COMPARED = [
    (date(2025, 12, 30), 4),
    (date(2026, 1, 31), 2),
    (date(2026, 2, 14), 2),
    (date(2026, 2, 28), 2),
    (date(2026, 3, 7), 3),
    (date(2026, 3, 28), 5),
    (date(2026, 4, 4), 3),
    (date(2026, 6, 8), 7),
    (date(2026, 10, 3), 3),
    (date(2026, 10, 24), 3),
    (date(2026, 10, 28), 5),
    (date(2026, 12, 30), 3),
]


def _passes() -> Iterator[datetime]:
    for first, days in COMPARED:
        now = _utc(first.year, first.month, first.day, 0, 0, 30)
        while now.date() < first + timedelta(days=days):
            yield now
            now += timedelta(minutes=59)


@pytest.mark.parametrize(
    "cron",
    ["30 7 * * *", "*/15 1-3 * * *", "0 2,14 * * mon-fri", "5 */6 1,15 */2 *", "30 2 28-31 3,10 sun"],
)
def test_a_schedule_without_a_zone_is_unchanged(cron: str) -> None:
    """The code before against the code now, over the days of `COMPARED`: a pass every 59 minutes (under the
    catch-up hour, so every window is seen), and the slower walk back every 17th pass."""
    served = _utc(2025, 12, 1)
    seen = 0
    for index, now in enumerate(_passes()):
        before = _window_start_before(cron, now)
        assert window_start(cron, now) == before, now
        seen += before is not None
        if index % 5 == 0:
            # The zone "UTC", said, takes the zoned path and lands on the same instants.
            assert window_start(cron, now, "UTC") == before, now
        if index % 17 == 0:
            was = _last_missed_before(cron, served, now)
            assert last_missed(cron, served, now) == was, now
            assert last_missed(cron, served, now, "UTC") == was, now
        served = before or served
    assert seen, "the chosen days hold no window of this cron"


# -- what a run is given -------------------------------------------------------------------------------------


def test_a_run_s_title_without_a_zone_is_unchanged() -> None:
    schedule = ScheduleConfig(name="early", cron="30 0 * * *", title="Early", body="Of {window}")

    request = schedules._request(schedule, _utc(2026, 10, 19, 22, 30))

    assert request["title"] == "Early — 2026-10-19 22:30 UTC"
    assert request["body"] == "Of 2026-10-19"


async def test_just_after_midnight_the_date_is_the_customer_s(setup: Fixture) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Project, ReceivedEvent, WorkItem
    from tranibor_api.db.session import session_scope

    declared = {
        "name": "early",
        "cron": "30 0 * * *",
        "time_zone": PARIS,
        "title": "Early pass",
        "body": "Of {window}",
    }
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        project.config = {**project.config, "schedules": [declared]}

    async def fire(now: datetime) -> dict[str, Any]:
        return await schedules.fire_schedules({"project_slug": setup.project_slug, "now": now.isoformat()})

    fired = await fire(_utc(2026, 10, 19, 22, 31))  # 00:31 on the 20th in Paris

    assert fired["opened"] == ["BILLING-API-early-20261019T2230Z"], fired  # the key stays in UTC
    async with session_scope() as session:
        item = (
            await session.execute(select(WorkItem).where(WorkItem.tracker_key == fired["opened"][0]))
        ).scalar_one()
        assert item.title == "Early pass — 2026-10-20 00:30 Europe/Paris"
        assert item.body_snapshot == "Of 2026-10-20"

    # Down over the next night: the window skipped is said in the customer's time.
    await fire(_utc(2026, 10, 21, 7, 0))
    async with session_scope() as session:
        summaries = (await session.execute(select(ReceivedEvent.summary))).scalars().all()
    assert any("missed: due 2026-10-21 00:30 Europe/Paris" in str(s) for s in summaries), summaries


async def test_the_two_passes_of_an_hour_open_two_work_items(setup: Fixture) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    declared = {"name": "often", "cron": "30 * * * *", "time_zone": PARIS, "title": "Often"}
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        project.config = {**project.config, "schedules": [declared]}

    opened = []
    for hour in (0, 1):  # 02:30 in Paris, twice
        now = _utc(2026, 10, 25, hour, 31).isoformat()
        opened += (await schedules.fire_schedules({"project_slug": setup.project_slug, "now": now}))["opened"]

    assert opened == ["BILLING-API-often-20261025T0030Z", "BILLING-API-often-20261025T0130Z"]
