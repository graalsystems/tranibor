# SPDX-License-Identifier: Apache-2.0
"""The organisation's use of the platform, added up from what is already recorded: nothing new is tracked.

A person is active on a day when the audit log holds a gesture of theirs, or the cost ledger a turn of a
discussion of theirs. A sign-in alone is not activity. Everything is read in the platform scope and leaves as
totals: no name, no id. A figure about fewer than `MINIMUM_PEOPLE` people (a count of them, or a count of
things that fewer than that made) is withheld; zero is told. Periods overlap, so two large totals that
differ by one person can still be compared, which this does not prevent."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import Date, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.functions import GenericFunction
from tranibor_core import utcnow

from ..db.models import (
    Agent,
    AgentSessionRecord,
    AuditLog,
    ConversationFeedback,
    CostLedger,
    HumanRequest,
    Membership,
    Organization,
    Project,
    User,
)
from ..db.session import session_scope
from ..schemas.adoption import Adoption, AdoptionCohort, AdoptionMonth, AdoptionPeriod
from . import person_artifacts

MINIMUM_PEOPLE = 5
DAYS, WEEKS, MONTHS, COHORT_WEEKS, RETURN_WEEKS = 14, 12, 6, 8, 4


class _day_of(GenericFunction[date]):  # noqa: N801 - a SQL function, named as `func.date` is
    """The UTC day of a timestamp, whatever zone the database session is in."""

    type = Date()
    inherit_cache = True


@compiles(_day_of)
def _day_of_as_stored(element: _day_of, compiler: SQLCompiler, **kw: Any) -> str:
    """SQLite keeps the UTC wall clock: its `date` is the UTC day."""
    return f"date({compiler.process(element.clauses, **kw)})"


@compiles(_day_of, "postgresql")
def _day_of_postgresql(element: _day_of, compiler: SQLCompiler, **kw: Any) -> str:
    # The zone is written in the statement, not bound: a bound one would make the selected and the grouped
    # expressions two different ones for PostgreSQL.
    return f"date(timezone('UTC', {compiler.process(element.clauses, **kw)}))"


def _as_date(value: Any) -> date:
    return date.fromisoformat(str(value)[:10])


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _month(day: date) -> str:
    return f"{day:%Y-%m}"


def _months_back(today: date, months: int) -> list[str]:
    last = today.year * 12 + today.month - 1
    return [f"{n // 12}-{n % 12 + 1:02d}" for n in range(last - months + 1, last + 1)]


def _told(people: int, figure: int | None = None) -> int | None:
    """The figure (else the number of people), or `None` when it is about one to four people."""
    if 0 < people < MINIMUM_PEOPLE:
        return None
    return people if figure is None else figure


async def _activity(session: AsyncSession, org_id: str, since: datetime) -> set[tuple[str, date]]:
    """(person, day) pairs, distinct, from the audit log and the discussions' cost lines."""
    day = _day_of(AuditLog.ts)
    gestures = await session.execute(
        select(AuditLog.actor_id, day)
        .where(
            AuditLog.org_id == org_id,
            AuditLog.actor_kind == "user",
            AuditLog.actor_id.is_not(None),
            AuditLog.ts >= since,
        )
        .group_by(AuditLog.actor_id, day)
    )
    projects = select(Project.id).where(Project.org_id == org_id)
    turn_day = _day_of(CostLedger.ts)
    turns = await session.execute(
        select(CostLedger.user_id, turn_day)
        .where(
            or_(CostLedger.org_id == org_id, CostLedger.project_id.in_(projects)),
            CostLedger.user_id.is_not(None),
            CostLedger.run_id.is_(None),
            CostLedger.imported.is_(False),
            CostLedger.ts >= since,
        )
        .group_by(CostLedger.user_id, turn_day)
    )
    return {(str(person), _as_date(when)) for rows in (gestures, turns) for person, when in rows.all()}


def _by_month(rows: Iterable[tuple[str, str, datetime]]) -> dict[str, tuple[int, int]]:
    """`month -> (people, things)` of (person, thing, when) rows, each thing counted once in a month."""
    people: dict[str, set[str]] = defaultdict(set)
    things: dict[str, set[str]] = defaultdict(set)
    for person, thing, when in rows:
        month = _month(when.date())
        people[month].add(person)
        things[month].add(thing)
    return {month: (len(people[month]), len(things[month])) for month in people}


async def _month_figures(
    session: AsyncSession, org_id: str, since: datetime
) -> dict[str, dict[str, tuple[int, int]]]:
    """Each column of a month, but `active`: `column -> month -> (people, things)`."""
    feedback = (
        await session.execute(
            select(
                ConversationFeedback.user_id,
                ConversationFeedback.id,
                ConversationFeedback.created_at,
                ConversationFeedback.rating,
            ).where(ConversationFeedback.org_id == org_id, ConversationFeedback.created_at >= since)
        )
    ).all()
    made, revisions, reads = await person_artifacts.gestures_since(session, org_id, since)
    discussions = (
        await session.execute(
            select(AgentSessionRecord.user_id, Agent.id, AgentSessionRecord.created_at)
            .join(
                Agent,
                (Agent.org_id == AgentSessionRecord.org_id) & (Agent.slug == AgentSessionRecord.agent_slug),
            )
            .where(
                AgentSessionRecord.org_id == org_id,
                AgentSessionRecord.created_at >= since,
                Agent.owner_id.is_not(None),
                Agent.owner_id != AgentSessionRecord.user_id,
            )
        )
    ).all()
    decided = (
        await session.execute(
            select(HumanRequest.decided_by, HumanRequest.id, HumanRequest.decided_at)
            .join(Project, Project.id == HumanRequest.project_id)
            .where(
                Project.org_id == org_id,
                HumanRequest.decided_at >= since,
                # An address: what the platform closed by itself is signed with its own name.
                HumanRequest.decided_by.contains("@"),
            )
        )
    ).all()
    return {
        "rated_up": _by_month((p, t, at) for p, t, at, rating in feedback if rating == "up"),
        "rated_down": _by_month((p, t, at) for p, t, at, rating in feedback if rating == "down"),
        "artifacts_made": _by_month(made),
        "artifacts_revised": _by_month(revisions),
        "artifacts_read_by_others": _by_month(reads),
        "agents_used_by_others": _by_month((person, agent, at) for person, agent, at in discussions),
        "decisions": _by_month((who, request, at) for who, request, at in decided if who and at),
    }


async def adoption(organisation: Organization, now: datetime | None = None) -> Adoption:
    now = now or utcnow()
    today = now.date()
    months = _months_back(today, MONTHS)
    since = now.replace(
        year=int(months[0][:4]), month=int(months[0][5:]), day=1, hour=0, minute=0, second=0, microsecond=0
    )
    async with session_scope(orgs="*") as platform:
        joined = dict(
            (
                await platform.execute(
                    select(Membership.user_id, func.min(Membership.created_at))
                    .join(User, User.id == Membership.user_id)
                    .where(Membership.org_id == organisation.id, User.is_service.is_(False))
                    .group_by(Membership.user_id)
                )
            )
            .tuples()
            .all()
        )
        # Members only: a gesture of someone who left, or of a machine's account, is not counted.
        active = {pair for pair in await _activity(platform, organisation.id, since) if pair[0] in joined}
        figures = await _month_figures(platform, organisation.id, since)

    by_day: dict[date, set[str]] = defaultdict(set)
    by_week: dict[date, set[str]] = defaultdict(set)
    by_month: dict[str, set[str]] = defaultdict(set)
    for person, day in active:
        by_day[day].add(person)
        by_week[_monday(day)].add(person)
        by_month[_month(day)].add(person)

    def periods(found: dict[date, set[str]], starts: list[date]) -> list[AdoptionPeriod]:
        return [AdoptionPeriod(start=start, active=_told(len(found.get(start, ())))) for start in starts]

    def month_row(month: str) -> AdoptionMonth:
        cells = {column: _told(*found.get(month, (0, 0))) for column, found in figures.items()}
        return AdoptionMonth(month=month, active=_told(len(by_month.get(month, ()))), **cells)

    this_week = _monday(today)
    arrivals: dict[date, set[str]] = defaultdict(set)
    for person, at in joined.items():
        arrivals[_monday(at.date())].add(person)
    cohorts: list[AdoptionCohort] = []
    for back in range(COHORT_WEEKS - 1, -1, -1):
        week = this_week - timedelta(weeks=back)
        people = arrivals.get(week, set())
        if not people:
            continue
        returned: list[int | None] = []
        for after in range(1, RETURN_WEEKS + 1):
            later = week + timedelta(weeks=after)
            if later > this_week:
                break
            came = len(people & by_week.get(later, set()))
            # A small group on either side is one: who came back, and who did not.
            small = len(people) < MINIMUM_PEOPLE or 0 < len(people) - came < MINIMUM_PEOPLE
            returned.append(None if small else _told(came))
        cohorts.append(AdoptionCohort(week=week, arrived=_told(len(people)), returned=returned))

    return Adoption(
        minimum_people=MINIMUM_PEOPLE,
        members=len(joined),
        activated=_told(len({person for person, _ in active})),
        days=periods(by_day, [today - timedelta(days=n) for n in range(DAYS - 1, -1, -1)]),
        weeks=periods(by_week, [this_week - timedelta(weeks=n) for n in range(WEEKS - 1, -1, -1)]),
        months=[month_row(month) for month in months],
        cohorts=cohorts,
    )
