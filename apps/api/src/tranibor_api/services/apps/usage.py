# SPDX-License-Identifier: Apache-2.0
"""What each customer uses and costs, month by month (S112-47, ADR 0393): counts and sums of what the platform
already records. No table of its own, and nothing is frozen: a month is computed each time it is read, and
says as of when.

**Figures only.** An organisation's administrator is told the usage of every customer, those whose project
they hold no role on too: a total that left them out would be wrong. The reads are therefore made in
`confidential.unfiltered`, and in the platform's scope, as the organisation's own month is (ADR 0383), with
every statement limited to the organisation or to its customers' projects. What leaves this module of a
project's work is a count or a sum: never a title, a text or a person's name. The customer's name and
reference are the installation's, which the administrator wrote.

**Callers.** `statement` (a month of every customer) and `of_installations` (some customers, some months) are
for any caller that has checked that whoever asks may manage the organisation's apps: the router, the list of
customers, or an extension. A fixed number of statements per month, whatever the number of customers.

**What each figure is.**

- `people`: who came to the customer's app (`usage_activity` at the door `app`: an opening, or work started).
  That row names no installation: a person counts for each customer they held a grant on during the month.
  Who holds several is counted for those where a session of theirs lived during the month, and for all of them
  when no session says which. Null once the month's names are past their retention.
- `decisions`: the requests on the project that a person decided, from the app or the console.
- `work_items`: those created in the month, by who opened them (`Openers`).
- `cost`: the ledger's model lines of the project, by the rule of the organisation's month (tool calls and
  imported lines left out), in the organisation's display currency (ADR 0214).
- `run_minutes`: how long the project's agent runs held a slot within the month (ADR 0383 §4: an upper bound
  for a run resumed after a person's answer).
- `phone_messages`: the messages a phone reported as sent.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Final

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_core.run_closure import OPEN_RUN_STATUSES

from ... import display_currency
from ...browser_sessions import APP_KIND
from ...config import get_settings
from ...db.models import (
    AppGrant,
    AppInstallation,
    AppPhoneMessage,
    CostLedger,
    HumanRequest,
    MailCursor,
    Organization,
    Project,
    Run,
    UserSession,
    WorkItem,
)
from ...db.models.usage import UsageActivity
from ...db.session import in_platform_scope
from .. import confidential
from ..project_health import PLATFORM_DECIDERS
from ..usage_activity import APP
from ..usage_months import NOT_AGENTS, last_months, month_after, starts_at
from .phone_events import SOURCE as PHONE

#: The months before the current one that a customer's own page shows.
HISTORY_MONTHS: Final = 6
_CENT_OF_CENT: Final = Decimal("0.0001")


@dataclass(frozen=True, slots=True)
class Openers:
    """Of a month's work items, how they were opened. `other`: a finding, another work item, a trigger that is
    neither a phone's nor a mailbox's, a machine account."""

    person: int = 0
    phone: int = 0
    mail: int = 0
    schedule: int = 0
    other: int = 0


@dataclass(frozen=True, slots=True)
class CustomerUsage:
    """One UTC month of one customer, the current one so far."""

    installation_id: str
    slug: str
    customer: str
    reference: str | None
    #: `YYYY-MM`.
    month: str
    #: Null: not known any more, which is not zero.
    people: int | None
    decisions: int
    work_items: int
    opened_by: Openers
    cost: Decimal
    currency: str
    run_minutes: int
    phone_messages: int
    as_of: datetime


@dataclass(frozen=True, slots=True)
class Statement:
    """A month of an organisation's customers, and what of its model spend is nobody's: the three add up to
    the organisation's own figure for the month, but for rounding."""

    month: str
    as_of: datetime
    currency: str
    customers: tuple[CustomerUsage, ...]
    #: Booked on the organisation and on no project.
    cost_without_project: Decimal
    #: Booked on a project that is no listed customer's: its own projects, members' spaces, removed customers.
    cost_of_other_projects: Decimal


def history_months(now: datetime) -> list[date]:
    """The `HISTORY_MONTHS` months before the current one, the oldest first."""
    return last_months(now, HISTORY_MONTHS + 1)[:-1]


def _utc(moment: datetime) -> datetime:
    stamped = aware(moment)
    assert stamped is not None
    return stamped.astimezone(UTC)


def _money(usd: float, eur: float, currency: display_currency.DisplayCurrency) -> Decimal:
    if currency.declared:
        value = currency.convert(usd)
    else:
        value = usd if currency.code == "USD" else eur
    return Decimal(str(value)).quantize(_CENT_OF_CENT, rounding=ROUND_HALF_UP)


def _model_lines(start: datetime, end: datetime) -> tuple[Any, ...]:
    """The lines of the ledger that are a month's model spend (`usage_months._spend`)."""
    return (
        CostLedger.imported.is_(False),
        CostLedger.kind != "tool",
        CostLedger.ts >= start,
        CostLedger.ts < end,
    )


async def _people(
    session: AsyncSession, org_id: str, month: date, start: datetime, end: datetime
) -> Counter[str]:
    """installation id → how many of its people came in the month."""
    rows = await session.execute(
        select(AppGrant.user_id, AppGrant.installation_id)
        .join(
            UsageActivity,
            and_(
                UsageActivity.org_id == AppGrant.org_id,
                UsageActivity.user_id == AppGrant.user_id,
                UsageActivity.month == month,
                UsageActivity.door == APP,
            ),
        )
        .where(
            AppGrant.org_id == org_id,
            AppGrant.created_at < end,
            or_(AppGrant.ended_at.is_(None), AppGrant.ended_at >= start),
        )
    )
    granted: defaultdict[str, set[str]] = defaultdict(set)
    for user_id, installation_id in rows.tuples():
        granted[user_id].add(installation_id)
    several = sorted(user for user, held in granted.items() if len(held) > 1)
    if several:
        lived = await session.execute(
            select(UserSession.user_id, UserSession.app_installation_id).where(
                UserSession.user_id.in_(several),
                UserSession.kind == APP_KIND,
                UserSession.created_at < end,
                UserSession.last_seen_at >= start,
            )
        )
        opened: defaultdict[str, set[str]] = defaultdict(set)
        for user_id, app_installation_id in lived.tuples():
            opened[user_id].add(str(app_installation_id))
        for user in several:
            granted[user] = (granted[user] & opened[user]) or granted[user]
    return Counter(installation for held in granted.values() for installation in held)


async def _work_items(
    session: AsyncSession, projects: Collection[str], start: datetime, end: datetime
) -> dict[str, Counter[str]]:
    """project id → how many work items of the month were opened, by each of `Openers`' names."""
    rows = await session.execute(
        select(WorkItem.project_id, WorkItem.initiated_by, func.count(WorkItem.id))
        .where(
            WorkItem.project_id.in_(projects),
            WorkItem.imported.is_(False),
            WorkItem.created_at >= start,
            WorkItem.created_at < end,
        )
        .group_by(WorkItem.project_id, WorkItem.initiated_by)
    )
    opened = rows.tuples().all()
    mailboxes = set(
        (
            await session.execute(
                select(MailCursor.project_id, MailCursor.trigger).where(MailCursor.project_id.in_(projects))
            )
        )
        .tuples()
        .all()
    )
    found: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for project_id, initiated_by, count in opened:
        kind, _, subject = (initiated_by or "").partition(":")
        if kind in ("person", "mcp"):
            by = "person"
        elif kind == "schedule":
            by = "schedule"
        elif kind == "trigger" and subject == PHONE:
            by = "phone"
        elif kind == "trigger" and (project_id, subject) in mailboxes:
            by = "mail"
        else:
            by = "other"
        found[project_id][by] += count
    return found


async def _run_minutes(
    session: AsyncSession, projects: Collection[str], start: datetime, end: datetime
) -> dict[str, int]:
    rows = await session.execute(
        select(Run.project_id, Run.admitted_at, Run.ended_at).where(
            Run.project_id.in_(projects),
            Run.imported.is_(False),
            func.coalesce(Run.backend, "").not_in(NOT_AGENTS),
            Run.admitted_at < end,
            or_(
                Run.ended_at > start, and_(Run.ended_at.is_(None), Run.status.in_(sorted(OPEN_RUN_STATUSES)))
            ),
        )
    )
    seconds: defaultdict[str, float] = defaultdict(float)
    for project_id, admitted, ended in rows.tuples():
        if admitted is None:  # pragma: no cover - the query leaves it out
            continue
        last = min(_utc(ended), end) if ended is not None else end
        seconds[project_id] += max((last - max(_utc(admitted), start)).total_seconds(), 0.0)
    return {project_id: round(total / 60) for project_id, total in seconds.items()}


async def _month(
    session: AsyncSession,
    organisation: Organization,
    rows: Sequence[AppInstallation],
    month: date,
    now: datetime,
) -> list[CustomerUsage]:
    """One month of each of `rows`. The caller has lifted the filters."""
    currency = display_currency.read(organisation.settings)
    start, end = starts_at(month), min(starts_at(month_after(month)), now)
    projects = [row.project_id for row in rows]
    # The names behind `people` are kept for some months only (`usage_months.purge_activity`).
    kept = month >= last_months(now, get_settings().usage_activity_retention_months + 1)[0]
    people = await _people(session, organisation.id, month, start, end) if kept else None
    decisions = dict(
        (
            await session.execute(
                select(HumanRequest.project_id, func.count(HumanRequest.id))
                .where(
                    HumanRequest.project_id.in_(projects),
                    HumanRequest.decided_at >= start,
                    HumanRequest.decided_at < end,
                    HumanRequest.decided_by.not_in(sorted(PLATFORM_DECIDERS)),
                )
                .group_by(HumanRequest.project_id)
            )
        )
        .tuples()
        .all()
    )
    opened = await _work_items(session, projects, start, end)
    costs = {
        project_id: _money(float(usd or 0.0), float(eur or 0.0), currency)
        for project_id, usd, eur in (
            await session.execute(
                select(CostLedger.project_id, func.sum(CostLedger.cost_usd), func.sum(CostLedger.cost_eur))
                .where(CostLedger.project_id.in_(projects), *_model_lines(start, end))
                .group_by(CostLedger.project_id)
            )
        ).tuples()
    }
    minutes = await _run_minutes(session, projects, start, end)
    sent = dict(
        (
            await session.execute(
                select(AppPhoneMessage.installation_id, func.count(AppPhoneMessage.id))
                .where(
                    AppPhoneMessage.installation_id.in_([row.id for row in rows]),
                    AppPhoneMessage.status == "sent",
                    AppPhoneMessage.reported_at >= start,
                    AppPhoneMessage.reported_at < end,
                )
                .group_by(AppPhoneMessage.installation_id)
            )
        )
        .tuples()
        .all()
    )
    found = []
    for row in rows:
        by = opened.get(row.project_id, Counter())
        found.append(
            CustomerUsage(
                installation_id=row.id,
                slug=row.slug,
                customer=row.customer,
                reference=row.reference,
                month=f"{month:%Y-%m}",
                people=None if people is None else people[row.id],
                decisions=decisions.get(row.project_id, 0),
                work_items=by.total(),
                opened_by=Openers(**by),
                cost=costs.get(row.project_id, _money(0.0, 0.0, currency)),
                currency=currency.code,
                run_minutes=minutes.get(row.project_id, 0),
                phone_messages=sent.get(row.id, 0),
                as_of=now,
            )
        )
    return found


async def of_installations(
    session: AsyncSession,
    organisation: Organization,
    rows: Sequence[AppInstallation],
    months: Sequence[date],
    *,
    now: datetime | None = None,
) -> dict[str, list[CustomerUsage]]:
    """installation id → its figures for each of `months` (first days) it existed in, in their order. `rows`
    are of `organisation`."""
    at = _utc(now or utcnow())
    found: dict[str, list[CustomerUsage]] = {row.id: [] for row in rows}
    async with confidential.unfiltered(session), in_platform_scope(session):
        for month in months:
            existed = [row for row in rows if _utc(row.created_at) < starts_at(month_after(month))]
            if existed:
                for usage in await _month(session, organisation, existed, month, at):
                    found[usage.installation_id].append(usage)
    return found


async def statement(
    session: AsyncSession, organisation: Organization, month: date, *, now: datetime | None = None
) -> Statement:
    """The month of every customer the organisation has now, by name. A customer removed since is not in it,
    and what its project cost is in `cost_of_other_projects`."""
    at = _utc(now or utcnow())
    currency = display_currency.read(organisation.settings)
    start, end = starts_at(month), min(starts_at(month_after(month)), at)
    async with confidential.unfiltered(session), in_platform_scope(session):
        rows = (
            (
                await session.execute(
                    select(AppInstallation)
                    .where(
                        AppInstallation.org_id == organisation.id,
                        AppInstallation.created_at < starts_at(month_after(month)),
                    )
                    .order_by(AppInstallation.customer, AppInstallation.slug)
                )
            )
            .scalars()
            .all()
        )
        customers = tuple(await _month(session, organisation, rows, month, at)) if rows else ()
        theirs = {row.project_id for row in rows}
        projects = select(Project.id).where(Project.org_id == organisation.id)
        lines = await session.execute(
            select(CostLedger.project_id, func.sum(CostLedger.cost_usd), func.sum(CostLedger.cost_eur))
            .where(
                or_(CostLedger.org_id == organisation.id, CostLedger.project_id.in_(projects)),
                *_model_lines(start, end),
            )
            .group_by(CostLedger.project_id)
        )
        nobody = [0.0, 0.0]
        others = [0.0, 0.0]
        for project_id, usd, eur in lines.tuples():
            if project_id in theirs:
                continue
            total = nobody if project_id is None else others
            total[0] += float(usd or 0.0)
            total[1] += float(eur or 0.0)
    return Statement(
        month=f"{month:%Y-%m}",
        as_of=at,
        currency=currency.code,
        customers=customers,
        cost_without_project=_money(nobody[0], nobody[1], currency),
        cost_of_other_projects=_money(others[0], others[1], currency),
    )
