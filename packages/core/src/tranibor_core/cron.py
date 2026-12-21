# SPDX-License-Identifier: Apache-2.0
"""A five-field cron with a time zone (S39-19): parse, match, next fire, minimum gap, and the cron as a
sentence (ADR 0338 §3, `sentence`).

Pure and dependency-free (`zoneinfo` only). Fields: minute, hour, day of month, month, day of week. Each
accepts `*`, a number, a range `a-b`, a list `a,b`, a step `*/n` or `a-b/n`; months and days accept their
three-letter names; day of week 0 and 7 are both Sunday. As in classic cron, when both day of month and day of
week are restricted a day matches if EITHER does.

Time zones: the expression is read in local time. A local time that does not exist (the hour skipped at the
spring DST change) never fires; one that exists twice (the autumn change) fires once, the first time it
happens."""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

_MONTHS = {
    n: i + 1
    for i, n in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}
_DAYS = {n: i for i, n in enumerate(["sun", "mon", "tue", "wed", "thu", "fri", "sat"])}
SEARCH_DAYS = 366


@dataclass(frozen=True)
class CronSpec:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = Sunday .. 6 = Saturday
    days_restricted: bool
    weekdays_restricted: bool


def _value(token: str, names: dict[str, int], low: int, high: int) -> int:
    number = names[token.lower()] if token.lower() in names else int(token)
    if not low <= number <= high:
        raise ValueError(f"{token!r} is outside {low}-{high}")
    return number


def _field(text: str, low: int, high: int, names: dict[str, int] | None = None) -> frozenset[int]:
    names = names or {}
    values: set[int] = set()
    for part in text.split(","):
        if not part:
            raise ValueError("empty list item")
        body, _, step_text = part.partition("/")
        step = 1
        if "/" in part:
            step = int(step_text)
            if step < 1:
                raise ValueError("a step is at least 1")
        if body == "*":
            first, last = low, high
        elif "-" in body:
            a, _, b = body.partition("-")
            first, last = _value(a, names, low, high), _value(b, names, low, high)
            if first > last:
                raise ValueError(f"descending range {body!r}")
        else:
            first = _value(body, names, low, high)
            last = high if "/" in part else first
        values.update(range(first, last + 1, step))
    return frozenset(values)


def parse(expression: str) -> CronSpec:
    """Raises `ValueError` with the reason when the expression is not a valid five-field cron."""
    fields = expression.split()
    if len(fields) != 5:
        raise ValueError(f"a cron has 5 fields (minute hour day month weekday), not {len(fields)}")
    try:
        minutes = _field(fields[0], 0, 59)
        hours = _field(fields[1], 0, 23)
        days = _field(fields[2], 1, 31)
        months = _field(fields[3], 1, 12, _MONTHS)
        weekdays = {d % 7 for d in _field(fields[4], 0, 7, _DAYS)}
    except (ValueError, KeyError) as error:
        raise ValueError(f"invalid cron {expression!r}: {error}") from error
    return CronSpec(
        minutes,
        hours,
        days,
        months,
        frozenset(weekdays),
        days_restricted=not fields[2].startswith("*"),
        weekdays_restricted=not fields[4].startswith("*"),
    )


def _timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception as error:  # ZoneInfoNotFoundError, ValueError (bad key)
        raise ValueError(f"unknown time zone {name!r}") from error


def _day_matches(spec: CronSpec, moment: datetime) -> bool:
    if moment.month not in spec.months:
        return False
    day_ok = moment.day in spec.days
    weekday_ok = (moment.weekday() + 1) % 7 in spec.weekdays
    if spec.days_restricted and spec.weekdays_restricted:
        return day_ok or weekday_ok
    return day_ok and weekday_ok


def matches(spec: CronSpec, moment: datetime) -> bool:
    """Whether `moment` (read as its own wall clock) is a fire minute of `spec`."""
    return moment.minute in spec.minutes and moment.hour in spec.hours and _day_matches(spec, moment)


def next_fire(expression: str, after: datetime, tz: str = "UTC") -> datetime:
    """The first fire strictly after `after`, in UTC. `ValueError` if none in a year."""
    spec, zone = parse(expression), _timezone(tz)
    local = after.astimezone(zone).replace(second=0, microsecond=0, tzinfo=None) + timedelta(minutes=1)
    limit = local + timedelta(days=SEARCH_DAYS)
    while local < limit:
        if not _day_matches(spec, local):  # skip the whole day
            local = local.replace(hour=0, minute=0) + timedelta(days=1)
            continue
        if local.hour not in spec.hours:  # skip the whole hour
            local = local.replace(minute=0) + timedelta(hours=1)
            continue
        if local.minute in spec.minutes:
            # fold=0 picks the first of an ambiguous time; a non-existent time does not round-trip.
            utc = local.replace(tzinfo=zone, fold=0).astimezone(UTC)
            if utc.astimezone(zone).replace(tzinfo=None) == local and utc > after:
                return utc
        local += timedelta(minutes=1)
    raise ValueError(f"cron {expression!r} never fires within {SEARCH_DAYS} days")


def min_gap(expression: str, tz: str = "UTC", samples: int = 50) -> int:
    """The shortest gap, in seconds, between two of the next `samples` fires."""
    moment = datetime(2026, 1, 1, tzinfo=UTC)
    fires = []
    for _ in range(samples):
        moment = next_fire(expression, moment, tz)
        fires.append(moment)
    if len(fires) < 2:
        raise ValueError("at least two samples are needed")
    return int(min((b - a).total_seconds() for a, b in itertools.pairwise(fires)))


# -- a schedule is a sentence (ADR 0338 §3) -----------------------------------------------------------------

_DAY_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
#: The week as a person reads it: Monday first.
_WEEK_ORDER = (1, 2, 3, 4, 5, 6, 0)


def _whole(field: str, low: int, high: int) -> int | None:
    """A whole number written as such (no sign, no step), within bounds, else None."""
    if not field.isdigit() or len(field) > 2:
        return None
    number = int(field)
    return number if low <= number <= high else None


def _weekday(field: str) -> int | None:
    """A day of the week, 0-7 as written (7 is Sunday again, folded once the list is read), or its name."""
    number = _whole(field, 0, 7)
    return number if number is not None else _DAYS.get(field.lower())


def _listed(field: str, one: Callable[[str], int | None]) -> list[int] | None:
    """A list of values and ranges (`1,3-5`), each read by `one`; None when any part is not one."""
    values: set[int] = set()
    for part in field.split(","):
        bounds = part.split("-")
        if len(bounds) > 2:
            return None
        first = one(bounds[0])
        if first is None:
            return None
        if len(bounds) == 1:
            values.add(first)
            continue
        last = one(bounds[1])
        if last is None or last < first:
            return None
        values.update(range(first, last + 1))
    return sorted(values)


def _ordinal(number: int) -> str:
    if number % 100 in (11, 12, 13):
        return f"{number}th"
    suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def sentence(expression: str, tz: str | None = None) -> str:
    """The cron in words, as the console says it (`apps/web/src/lib/schedule.ts`, `describeSchedule`): "Every
    Thursday at 13:00 (Europe/Paris)", "On the 1st of every month at 9:00". The time zone is the schedule's,
    left out when none is given. A cron that cannot be said in words (a step, a month, both kinds of day) is
    given back as is, with a note that says so: never guessed. The same reading as the console's, so that one
    schedule reads the same in the API's answers and on its page."""
    zone = f" ({tz.strip()})" if tz and tz.strip() else ""
    words = _in_words(expression)
    if words is None:
        return f"{expression.strip()}{zone}: a cron that cannot be said in words, it runs as written"
    return f"{words}{zone}"


def _in_words(expression: str) -> str | None:
    fields = expression.split()
    if len(fields) != 5:
        return None
    minute_field, hour_field, dom, month, dow = fields
    minute = _whole(minute_field, 0, 59)
    if minute is None or month != "*":
        return None
    if hour_field == "*":
        return f"Every hour, at minute {minute}" if dom == "*" and dow == "*" else None
    hours = _listed(hour_field, lambda part: _whole(part, 0, 23))
    if hours is None:
        return None
    time = _and([f"{hour}:{minute:02d}" for hour in hours])
    if dom != "*":
        day = _whole(dom, 1, 31)
        return f"On the {_ordinal(day)} of every month at {time}" if day is not None and dow == "*" else None
    if dow == "*":
        return f"Every day at {time}"
    days = _listed(dow, _weekday)
    if days is None:
        return None
    week = sorted({day % 7 for day in days})
    if len(week) == 7:
        return f"Every day at {time}"
    if week == [1, 2, 3, 4, 5]:
        return f"Every weekday, Monday to Friday, at {time}"
    return f"Every {_and([_DAY_NAMES[day] for day in _WEEK_ORDER if day in week])} at {time}"
