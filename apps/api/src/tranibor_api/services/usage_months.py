# SPDX-License-Identifier: Apache-2.0
"""An organisation's figures, month by month, and the closing of the finished months (ADR 0383).

A month is one of four things:

- `unknown`: it ended before activity was recorded. It has no figure, and never reads as zero;
- `open`: the current month, computed when it is read;
- `closing`: over, still computed when it is read, for the `GRACE` in which a late line may be written;
- `closed`: its figures are frozen in `usage_months`. Purges, deletions and merges change them no more.

`usage_loop` does what the clock asks, in every replica as the other periodic jobs: each pass gives every
organisation its row for each month recorded (`open_months`), closes what is over (`close_month`, a
conditional update that one replica wins), then deletes the named activity past its retention
(`purge_activity`), closed months only.

The figures are read in the platform's scope: a member's personal space is counted in its organisation, and
nothing but a count comes out.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final, cast

from sqlalchemy import CursorResult, and_, delete, exists, func, or_, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_core.run_closure import OPEN_RUN_STATUSES

from ..config import get_settings
from ..db.models import AppInstallation, AuditLog, CostLedger, Organization, Project, Run, User
from ..db.models.usage import UsageActivity, UsageMonthRow
from ..db.session import ALL_ORGS, session_scope
from ..logging import get_logger
from ..schemas.measures import HealthOrigins
from ..schemas.usage import (
    PlatformUsage,
    UsageDepartment,
    UsageDepartments,
    UsageDoors,
    UsageFigures,
    UsageMonth,
    UsageReport,
    UsageWork,
)
from .capacity import JOB_BACKEND
from .confidential import ALL_PROJECTS
from .project_health import CANCELLED, DECLINED, DELIVERED, ORIGINS, ended_in_organisation
from .usage_activity import APP, DOORS, month_of

log = get_logger("tranibor.usage")

MONTHS_DEFAULT: Final = 12
MONTHS_MAX: Final = 36
#: How long after its end a month is still computed: a cost line or an ending booked late is in it.
GRACE: Final = timedelta(days=2)
#: The smallest group of people a department is shown for.
DEPARTMENT_MINIMUM: Final = 5
#: `runs.backend` of what is no agent: a `job` step (ADR 0332), and a decision step, which holds no slot
#: (`tranibor_orchestrator.activities.decision.DECISION_BACKEND`).
NOT_AGENTS: Final = (JOB_BACKEND, "decision")


# ───────────────────────── months ─────────────────────────


def month_after(month: date) -> date:
    return (month + timedelta(days=32)).replace(day=1)


def last_months(now: datetime, count: int) -> list[date]:
    """The last `count` months, the current one last."""
    months = [month_of(now)]
    while len(months) < count:
        months.append((months[-1] - timedelta(days=1)).replace(day=1))
    return months[::-1]


def starts_at(month: date) -> datetime:
    return datetime.combine(month, time.min, tzinfo=UTC)


def _utc(moment: datetime) -> datetime:
    stamped = aware(moment)
    assert stamped is not None
    return stamped.astimezone(UTC)


def recorded_from(month: date, began: datetime | None, born: datetime) -> datetime | None:
    """Since when the activity of `month` was recorded, for an organisation born at `born`, where the instance
    began recording at `began`. `None` when it was not: the month was over before either."""
    since = max(starts_at(month), born, *([began] if began else []))
    return since if began is not None and since < starts_at(month_after(month)) else None


async def recording_began(session: AsyncSession) -> datetime | None:
    """When this instance began recording activity: the earliest instant any month kept. Platform scope."""
    first = (await session.execute(select(func.min(UsageMonthRow.recorded_from)))).scalar_one_or_none()
    return _utc(first) if first is not None else None


# ───────────────────────── one month's figures ─────────────────────────


@dataclass(frozen=True, slots=True)
class Agents:
    """What the runs of a window add up to."""

    peak: int = 0
    peak_at: datetime | None = None
    hours: float = 0.0


def agents_at_work(intervals: Iterable[tuple[datetime, datetime]], start: datetime, end: datetime) -> Agents:
    """The most intervals open at one instant of `[start, end)`, when that was first reached, and their summed
    hours. An interval is clipped to the window. One that ends when another starts does not overlap it: a slot
    passed from one run to the next is one slot."""
    changes: list[tuple[datetime, int]] = []
    seconds = 0.0
    for began, ended in intervals:
        first, last = max(began, start), min(ended, end)
        if last <= first:
            continue
        changes += [(first, 1), (last, -1)]
        seconds += (last - first).total_seconds()
    running = peak = 0
    peak_at: datetime | None = None
    for at, change in sorted(changes):  # at the same instant, -1 comes first
        running += change
        if running > peak:
            peak, peak_at = running, at
    return Agents(peak=peak, peak_at=peak_at, hours=round(seconds / 3600, 2))


def departments_of(people: Iterable[str | None], minimum: int = DEPARTMENT_MINIMUM) -> UsageDepartments:
    """The people per department, one entry of `people` each. A group under `minimum` names nobody: it is
    added to the others' line, which is withheld when it is itself under it."""
    groups = Counter((name or "").strip() or None for name in people)
    shown = [(name, count) for name, count in groups.items() if count >= minimum]
    other = sum(count for count in groups.values() if count < minimum)
    return UsageDepartments(
        minimum=minimum,
        shown=[
            UsageDepartment(department=name, people=count)
            for name, count in sorted(shown, key=lambda group: (-group[1], group[0] is None, group[0] or ""))
        ],
        other=other if other == 0 or other >= minimum else None,
        other_withheld=0 < other < minimum,
    )


async def agents_of(session: AsyncSession, org_id: str, start: datetime, end: datetime) -> tuple[Agents, int]:
    """The agents of `[start, end)` and, among their runs, how many were resumed after a person's answer: the
    time their sandbox waited is not recorded, so it is in their interval (ADR 0383 §4)."""
    rows = (
        await session.execute(
            select(Run.admitted_at, Run.ended_at, Run.tokens["resumed"].as_integer())
            .join(Project, Project.id == Run.project_id)
            .where(
                Project.org_id == org_id,
                Run.imported.is_(False),
                func.coalesce(Run.backend, "").not_in(NOT_AGENTS),
                Run.admitted_at < end,
                or_(
                    Run.ended_at > start,
                    and_(Run.ended_at.is_(None), Run.status.in_(sorted(OPEN_RUN_STATUSES))),
                ),
            )
        )
    ).tuples()
    intervals: list[tuple[datetime, datetime]] = []
    resumed = 0
    for admitted, ended, again in rows:
        if admitted is None:  # pragma: no cover - the query leaves it out
            continue
        intervals.append((_utc(admitted), _utc(ended) if ended is not None else end))
        resumed += bool(again)
    return agents_at_work(intervals, start, end), resumed


async def _spend(session: AsyncSession, org_id: str, start: datetime, end: datetime) -> float:
    """What models cost: the ledger's lines of the organisation and of its projects, tool calls left out."""
    projects = select(Project.id).where(Project.org_id == org_id)
    total = (
        await session.execute(
            select(func.sum(CostLedger.cost_usd)).where(
                or_(CostLedger.org_id == org_id, CostLedger.project_id.in_(projects)),
                CostLedger.imported.is_(False),
                CostLedger.kind != "tool",
                CostLedger.ts >= start,
                CostLedger.ts < end,
            )
        )
    ).scalar_one_or_none()
    return round(float(total or 0.0), 4)


async def people_of(session: AsyncSession, org_id: str, month: date) -> list[tuple[str, str, str | None]]:
    """(person, door, department) of each row of the month."""
    rows = await session.execute(
        select(UsageActivity.user_id, UsageActivity.door, User.department)
        .join(User, User.id == UsageActivity.user_id)
        .where(UsageActivity.org_id == org_id, UsageActivity.month == month)
    )
    return [(person, door, department) for person, door, department in rows.tuples()]


def members_among(people: Iterable[tuple[str, str, str | None]]) -> dict[str, str | None]:
    """person → department, of those who were active otherwise than through an app. The people of apps are a
    partner's customers, not members (ADR 0392): their door is shown, and they are counted nowhere else."""
    return {person: department for person, door, department in people if door != APP}


async def installed_apps(session: AsyncSession, org_id: str, start: datetime, end: datetime) -> int:
    """The app installations of the organisation that were not suspended on at least one day of
    `[start, end)` (S112-67): a count, which cuts nothing. A removed one is read from the audit
    (`app.remove`), counted when it was made before `end` and removed after `start`. A suspension that was
    lifted is not remembered: the figure of a month is what the rows say when it is computed."""
    found = await session.execute(
        select(AppInstallation.id)
        .where(
            AppInstallation.org_id == org_id,
            AppInstallation.created_at < end,
            or_(AppInstallation.suspended_at.is_(None), AppInstallation.suspended_at > start),
        )
        .execution_options(**ALL_PROJECTS)
    )
    present = set(found.scalars())
    removed = await session.execute(
        select(AuditLog.target_id).where(
            AuditLog.org_id == org_id, AuditLog.action == "app.remove", AuditLog.ts >= start
        )
    )
    gone = {target for target in removed.scalars() if target}
    if gone:
        born_later = await session.execute(
            select(AuditLog.target_id).where(
                AuditLog.org_id == org_id,
                AuditLog.action == "app.install",
                AuditLog.ts >= end,
                AuditLog.target_id.in_(sorted(gone)),
            )
        )
        gone -= set(born_later.scalars())
    return len(present | gone)


async def figures_of(session: AsyncSession, org_id: str, month: date, now: datetime) -> UsageFigures:
    """The figures of `month`, up to `now` when it is not over. The session is in the platform's scope."""
    start, end = starts_at(month), min(starts_at(month_after(month)), _utc(now))
    people = await people_of(session, org_id, month)
    doors = Counter(door for _, door, _ in people)
    members = members_among(people)
    agents, resumed = await agents_of(session, org_id, start, end)
    ended = await ended_in_organisation(session, org_id, start, end)

    def by_origin(ending: str) -> HealthOrigins:
        return HealthOrigins(**{origin: ended[(ending, origin)] for origin in ORIGINS})

    return UsageFigures(
        active_people=len(members),
        active_by_door=UsageDoors(**{door: doors[door] for door in DOORS}),
        app_people=len({person for person, door, _ in people if door == APP}),
        installed_apps=await installed_apps(session, org_id, start, end),
        departments=departments_of(members.values()),
        peak_agents=agents.peak,
        peak_agents_at=agents.peak_at,
        agent_hours=agents.hours,
        resumed_runs=resumed,
        work=UsageWork(
            delivered=by_origin(DELIVERED), declined=by_origin(DECLINED), cancelled=by_origin(CANCELLED)
        ),
        spend_usd=await _spend(session, org_id, start, end),
    )


# ───────────────────────── the reports ─────────────────────────


async def _month(
    session: AsyncSession,
    organisation: Organization,
    month: date,
    row: UsageMonthRow | None,
    began: datetime | None,
    now: datetime,
) -> UsageMonth:
    born = _utc(organisation.created_at)
    after = month_after(month)
    since = _utc(row.recorded_from) if row is not None else recorded_from(month, began, born)
    label = f"{month:%Y-%m}"
    if since is None:
        return UsageMonth(month=label, start=month, end=after, state="unknown")
    closed = row is not None and row.closed_at is not None and row.figures is not None
    figures = (
        UsageFigures.model_validate(row.figures)
        if closed and row is not None
        else await figures_of(session, organisation.id, month, now)
    )
    return UsageMonth(
        month=label,
        start=month,
        end=after,
        state="closed" if closed else ("open" if month == month_of(now) else "closing"),
        recorded_from=since,
        people_partial=since > max(starts_at(month), born),
        closed_at=_utc(row.closed_at) if closed and row is not None and row.closed_at else None,
        figures=figures,
    )


async def _report(
    session: AsyncSession,
    organisation: Organization,
    months: Sequence[date],
    began: datetime | None,
    now: datetime,
) -> UsageReport:
    rows = {
        row.month: row
        for row in (
            await session.execute(
                select(UsageMonthRow).where(
                    UsageMonthRow.org_id == organisation.id, UsageMonthRow.month >= months[0]
                )
            )
        ).scalars()
    }
    return UsageReport(
        org=organisation.slug,
        name=organisation.name,
        read_at=now,
        months=[await _month(session, organisation, m, rows.get(m), began, now) for m in months],
    )


async def organisation_usage(
    session: AsyncSession, organisation: Organization, months: int, now: datetime | None = None
) -> UsageReport:
    """The organisation's last `months` months. The session is in the platform's scope."""
    at = _utc(now or utcnow())
    # An instance whose loop has not passed yet began recording now, not never: the current month is open.
    began = await recording_began(session) or at
    return await _report(session, organisation, last_months(at, months), began, at)


async def platform_usage(session: AsyncSession, months: int, now: datetime | None = None) -> PlatformUsage:
    """Every organisation's last `months` months, by slug. The session is in the platform's scope."""
    at = _utc(now or utcnow())
    began = await recording_began(session) or at
    wanted = last_months(at, months)
    organisations = (await session.execute(select(Organization).order_by(Organization.slug))).scalars().all()
    return PlatformUsage(
        read_at=at,
        organisations=[await _report(session, one, wanted, began, at) for one in organisations],
    )


# ───────────────────────── what the clock asks ─────────────────────────


async def open_months(session: AsyncSession, now: datetime) -> int:
    """Gives each organisation its row for every month recorded so far, the current one included; how many
    were new. The first pass of the instance says when the recording began: now."""
    began = await recording_began(session) or _utc(now)
    held = set((await session.execute(select(UsageMonthRow.org_id, UsageMonthRow.month))).tuples().all())
    organisations = (await session.execute(select(Organization.id, Organization.created_at))).tuples().all()
    fresh: list[dict[str, Any]] = []
    month = month_of(began)
    while month <= month_of(now):
        for org_id, created_at in organisations:
            since = recorded_from(month, began, _utc(created_at))
            if since is not None and (org_id, month) not in held:
                fresh.append({"org_id": org_id, "month": month, "recorded_from": since})
        month = month_after(month)
    if fresh:
        insert: Any = postgresql.insert if session.get_bind().dialect.name == "postgresql" else sqlite.insert
        await session.execute(
            insert(UsageMonthRow).on_conflict_do_nothing(index_elements=["org_id", "month"]), fresh
        )
    return len(fresh)


async def months_to_close(session: AsyncSession, now: datetime) -> list[tuple[str, date]]:
    """The months over for more than `GRACE` that nobody closed, the oldest first."""
    over = month_of(_utc(now) - GRACE)
    rows = await session.execute(
        select(UsageMonthRow.org_id, UsageMonthRow.month)
        .where(UsageMonthRow.closed_at.is_(None), UsageMonthRow.month < over)
        .order_by(UsageMonthRow.month, UsageMonthRow.org_id)
    )
    return [(org_id, month) for org_id, month in rows.tuples()]


async def close_month(session: AsyncSession, org_id: str, month: date, now: datetime) -> bool:
    """Freezes the month's figures, once: of two replicas that computed them, the second changes nothing."""
    figures = await figures_of(session, org_id, month, now)
    done = await session.execute(
        update(UsageMonthRow)
        .where(
            UsageMonthRow.org_id == org_id, UsageMonthRow.month == month, UsageMonthRow.closed_at.is_(None)
        )
        .values(closed_at=_utc(now), figures=figures.model_dump(mode="json"))
        .execution_options(synchronize_session=False)
    )
    return cast(CursorResult[Any], done).rowcount == 1


async def purge_activity(session: AsyncSession, now: datetime, retention_months: int) -> int:
    """Deletes who was active in the months past the retention, which keeps the last `retention_months` before
    the current one. A month nobody closed yet keeps its rows: its figures still come from them."""
    oldest_kept = last_months(_utc(now), retention_months + 1)[0]
    closed = exists().where(
        UsageMonthRow.org_id == UsageActivity.org_id,
        UsageMonthRow.month == UsageActivity.month,
        UsageMonthRow.closed_at.is_not(None),
    )
    gone = await session.execute(
        delete(UsageActivity)
        .where(UsageActivity.month < oldest_kept, closed)
        .execution_options(synchronize_session=False)
    )
    return int(cast(CursorResult[Any], gone).rowcount or 0)


async def usage_pass(now: datetime | None = None, retention_months: int | None = None) -> dict[str, int]:
    """One pass. Each month is closed in a transaction of its own: one that fails stays open for the next
    pass, and the others are closed."""
    at = _utc(now or utcnow())
    keep = retention_months or get_settings().usage_activity_retention_months
    async with session_scope(orgs=ALL_ORGS) as session:
        opened = await open_months(session, at)
    async with session_scope(orgs=ALL_ORGS) as session:
        due = await months_to_close(session, at)
    closed = 0
    for org_id, month in due:
        try:
            async with session_scope(orgs=ALL_ORGS) as session:
                closed += await close_month(session, org_id, month, at)
        except Exception as failure:
            log.warning("usage.month_not_closed", org_id=org_id, month=f"{month:%Y-%m}", error=str(failure))
    async with session_scope(orgs=ALL_ORGS) as session:
        purged = await purge_activity(session, at, keep)
    return {"opened": opened, "closed": closed, "purged": purged}


async def usage_loop(interval_s: float) -> None:
    """The background task of every replica: a pass at start, then one per interval."""
    while True:
        try:
            done = await usage_pass()
            if any(done.values()):
                log.info("usage.pass", **done)
        except asyncio.CancelledError:
            raise
        except Exception as failure:
            log.warning("usage.pass_failed", error=str(failure))
        await asyncio.sleep(interval_s)
