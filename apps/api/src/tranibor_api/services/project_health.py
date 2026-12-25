# SPDX-License-Identifier: Apache-2.0
"""A project's health, week by week, from the platform's own records (ADR 0347).

On 2026-12-20 an operator's production project was audited by hand: most of its work items were born of
agents' findings, most of those were cancelled, they cost more than the planned work, and one person carried
every human decision. Whether a triage, a digest (ADR 0343) or automatic approvals (ADR 0331) lowered that
load could only be told by redoing the audit. This module answers it for any project, in any trade (ADR
0181): it reads outcomes, terminal states, actor kinds, initiators and finding links, never a state's name.

Per ISO week (UTC, Monday to Monday) over the last `weeks`, the current one included:

- **born**: the origin of the work items created in the week (`HealthOrigins`);
- **ended**: how the ones that ended in the week ended, and the backlog the week closed on;
- **spend and runs**: what the project's work items spent and how many runs started, per delivered work item;
- **human decisions**: the requests a person decided, by kind, how many people, the share of the busiest one;
- **platform decisions**: the steps the platform took by a `when` out of a state a person also leaves by;
- **lead time**: creation to the first entry into a delivering state, median and p90;
- **gate failures and retries** per delivered work item.

A work item the caller may not read (ADR 0114) is counted in none of it, and the answer says how many were
left out. The reads are a fixed number of statements, whatever the rows.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only
from sqlalchemy.sql.elements import ColumnElement
from tranibor_contracts import EventType, HumanActor, StateOutcome, SystemActor, Workflow
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_core.run_journal import GATE_OUTCOME

from ..db.models import CostLedger, Event, Finding, HumanRequest, Project, Run, RunEvent, WorkItem
from ..knowledge.marked import readable_ids
from ..rbac import Principal
from ..schemas import (
    HealthDecisions,
    HealthDrift,
    HealthEnded,
    HealthLeadTime,
    HealthOrigins,
    ProjectHealth,
    ProjectHealthWeek,
)
from .definitions import work_item_workflows, workflow_model

WEEKS_DEFAULT = 8
WEEKS_MAX = 26
#: The complete weeks the last complete week is set against for a drift (ADR 0347 §6).
DRIFT_BASELINE_WEEKS = 4
#: A measure that rose by more than this share over its baseline drifts.
DRIFT_THRESHOLD = 0.25
#: Who closes a request when no person does: a superseded duplicate, a work item that ended, a simulation.
PLATFORM_DECIDERS = frozenset({"the platform", "tranibor", "platform", "simulation"})
#: A request decided this long before the window still tells a person's step from the platform's.
DECISIONS_LOOK_BACK = timedelta(days=1)
#: Each initiator kind's origin (`services/initiator.py`); a kind not named here is `other`.
ORIGIN_OF_INITIATOR: Mapping[str, str] = {
    "finding": "finding",
    "person": "person",
    "mcp": "person",
    "tracker": "person",
    "trial": "person",
    "schedule": "automation",
    "trigger": "automation",
    "subscriber": "automation",
    "machine": "automation",
    "a2a": "automation",
    "work_item": "derived",
}
ORIGINS = ("finding", "digest", "person", "automation", "derived", "other")
#: The reason a stopped work item's last move carries (`close_out`, ADR 0308 §6).
STOPPED_REASON = "stopped"
DELIVERED, DECLINED, CANCELLED = "delivered", "declined", "cancelled"


# ───────────────────────── what a workflow says, read once per version ─────────────────────────


@dataclass(frozen=True, slots=True)
class Shape:
    """What health reads of one workflow version: no state is named, each is read by its declaration."""

    #: Each terminal state and how it ends a work item; the abandon state is `cancelled`, whatever it says.
    ends: Mapping[str, str]
    #: `(from, to)` that a system step guarded by a `when` takes, out of a state a person also leaves by.
    automatic: frozenset[tuple[str, str]]
    #: The keys of the human steps leaving each state (`Transition.key`, as a request records it).
    human_steps: Mapping[str, frozenset[str]]


def shape_of(workflow: Workflow) -> Shape:
    abandon = (
        workflow.defaults.needs_human.on_abandon
        if workflow.defaults and workflow.defaults.needs_human
        else None
    )
    ends = {
        name: CANCELLED
        if name == abandon
        else (DELIVERED if state.outcome is StateOutcome.SUCCESS else str(state.outcome))
        for name, state in workflow.states.items()
        if state.terminal
    }
    human: dict[str, set[str]] = {}
    for transition in workflow.transitions:
        if isinstance(workflow.actor_of(transition), HumanActor):
            human.setdefault(transition.from_, set()).add(transition.key)
    automatic = {
        (transition.from_, transition.to)
        for transition in workflow.transitions
        if transition.when
        and isinstance(workflow.actor_of(transition), SystemActor)
        and transition.from_ in human
    }
    return Shape(
        ends=ends,
        automatic=frozenset(automatic),
        human_steps={state: frozenset(keys) for state, keys in human.items()},
    )


# ───────────────────────── the facts, as the database holds them ─────────────────────────


@dataclass(slots=True)
class ItemFacts:
    id: str
    created_at: datetime
    closed_at: datetime | None
    origin: str
    #: `delivered`, `declined`, `cancelled`; `None` while it runs.
    ended_as: str | None
    #: When it first entered a delivering state; `None` when it was not delivered.
    delivered_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Decided:
    work_item_id: str
    kind: str
    by: str
    at: datetime


@dataclass(slots=True)
class Facts:
    items: dict[str, ItemFacts] = field(default_factory=dict)
    decisions: list[Decided] = field(default_factory=list)
    #: (work item, when) of each step the platform took in a person's place.
    automatic: list[tuple[str, datetime]] = field(default_factory=list)
    #: (work item, when, attempt) of each run started.
    runs: list[tuple[str, datetime, int]] = field(default_factory=list)
    #: (work item, when) of each guarantee judged failed.
    gate_failures: list[tuple[str, datetime]] = field(default_factory=list)
    #: (work item, when, usd) of each cost line.
    spend: list[tuple[str, datetime, float]] = field(default_factory=list)
    withheld: int = 0


def origin_of(initiated_by: str | None, findings_linked: int) -> str:
    """A work item two findings or more were filed into is a digest (ADR 0343); one a finding was filed into,
    or a finding started, is a finding's; otherwise its initiator's kind says."""
    if findings_linked >= 2:
        return "digest"
    kind = (initiated_by or "").split(":", 1)[0]
    if findings_linked == 1:
        return "finding"
    return ORIGIN_OF_INITIATOR.get(kind, "other")


def is_a_person(decided_by: str | None, decision: Mapping[str, Any] | None) -> bool:
    """A request a person decided: neither superseded nor closed by the platform itself."""
    if not decided_by or (decision or {}).get("superseded"):
        return False
    return decided_by not in PLATFORM_DECIDERS and not decided_by.startswith("system:")


async def _findings_linked(session: AsyncSession, *items: ColumnElement[bool]) -> dict[str | None, int]:
    """How many findings were filed into each of the work items the criteria select."""
    rows = await session.execute(
        select(Finding.created_work_item_id, func.count(Finding.id))
        .join(WorkItem, WorkItem.id == Finding.created_work_item_id)
        .where(*items)
        .group_by(Finding.created_work_item_id)
    )
    return dict(rows.tuples().all())


async def _shapes(session: AsyncSession, items: Sequence[WorkItem]) -> dict[str, Shape]:
    """Each work item's `Shape`, by its id: one reading per workflow version."""
    workflows = await work_item_workflows(session, items)
    shapes: dict[str, Shape] = {}
    shape_by_item: dict[str, Shape] = {}
    for item in items:
        row = workflows.get(item.id)
        key = row.id if row is not None else ""
        if key not in shapes:
            shapes[key] = shape_of(workflow_model(row))
        shape_by_item[item.id] = shapes[key]
    return shape_by_item


async def load_facts(session: AsyncSession, project: Project, principal: Principal, start: datetime) -> Facts:
    """Everything the weeks since `start` are computed from, in a number of statements that does not grow with
    the rows. Demonstration imports (ADR 0216) are left out: nothing measured them."""
    rows = list(
        (
            await session.execute(
                select(WorkItem)
                .options(
                    load_only(
                        WorkItem.id,
                        WorkItem.project_id,
                        WorkItem.workflow_def_id,
                        WorkItem.state,
                        WorkItem.restricted_knowledge,
                        WorkItem.created_at,
                        WorkItem.closed_at,
                        WorkItem.initiated_by,
                    )
                )
                .where(
                    WorkItem.project_id == project.id,
                    WorkItem.imported.is_(False),
                    or_(WorkItem.closed_at.is_(None), WorkItem.closed_at >= start),
                )
            )
        ).scalars()
    )
    seen = await readable_ids(session, principal, rows, project.org_id)
    facts = Facts(withheld=sum(1 for row in rows if row.id not in seen))
    items = [row for row in rows if row.id in seen]
    linked = await _findings_linked(
        session,
        WorkItem.project_id == project.id,
        or_(WorkItem.closed_at.is_(None), WorkItem.closed_at >= start),
    )
    shape_by_item = await _shapes(session, items)

    moves = (
        await session.execute(
            select(Event.work_item_id, Event.ts, Event.payload)
            .where(
                Event.project_id == project.id,
                Event.type == EventType.WORKITEM_STATE_CHANGED,
                Event.ts >= start,
            )
            .order_by(Event.ts, Event.id)
        )
    ).tuples()
    by_item: dict[str, list[tuple[datetime, Mapping[str, Any]]]] = {}
    for work_item_id, ts, payload in moves:
        if work_item_id in seen:
            by_item.setdefault(str(work_item_id), []).append((_utc(ts), dict(payload or {})))

    requests = (
        await session.execute(
            select(
                HumanRequest.work_item_id,
                HumanRequest.kind,
                HumanRequest.transition_id,
                HumanRequest.decided_by,
                HumanRequest.decided_at,
                HumanRequest.decision,
            ).where(
                HumanRequest.project_id == project.id,
                HumanRequest.decided_at >= start - DECISIONS_LOOK_BACK,
            )
        )
    ).tuples()
    stepped: dict[str, list[tuple[str, datetime]]] = {}
    for work_item_id, kind, transition_id, decided_by, decided_at, decision in requests:
        if work_item_id not in seen or decided_at is None or not is_a_person(decided_by, decision):
            continue
        at = _utc(decided_at)
        stepped.setdefault(str(work_item_id), []).append((str(transition_id or ""), at))
        if at >= start:
            facts.decisions.append(Decided(str(work_item_id), str(kind), str(decided_by), at))

    for item in items:
        shape = shape_by_item[item.id]
        history = by_item.get(item.id, [])
        facts.items[item.id] = _item_facts(item, shape, history, linked.get(item.id, 0))
        facts.automatic += [
            (item.id, at) for at in _automatic_steps(shape, history, stepped.get(item.id, []))
        ]

    runs = (
        await session.execute(
            select(Run.work_item_id, Run.started_at, Run.attempt).where(
                Run.project_id == project.id, Run.imported.is_(False), Run.started_at >= start
            )
        )
    ).tuples()
    facts.runs = [(str(w), _utc(at), int(attempt or 1)) for w, at, attempt in runs if w in facts.items and at]

    verdicts = (
        await session.execute(
            select(Run.work_item_id, RunEvent.ts, RunEvent.payload)
            .join(Run, Run.id == RunEvent.run_id)
            .where(Run.project_id == project.id, RunEvent.type == GATE_OUTCOME, RunEvent.ts >= start)
        )
    ).tuples()
    facts.gate_failures = [
        (str(w), _utc(ts))
        for w, ts, payload in verdicts
        if w in facts.items and not (payload or {}).get("passed") and not (payload or {}).get("pending")
    ]

    lines = (
        await session.execute(
            select(CostLedger.work_item_id, CostLedger.ts, CostLedger.cost_usd).where(
                CostLedger.project_id == project.id,
                CostLedger.imported.is_(False),
                CostLedger.work_item_id.is_not(None),
                CostLedger.ts >= start,
            )
        )
    ).tuples()
    facts.spend = [(str(w), _utc(ts), float(usd or 0.0)) for w, ts, usd in lines if w in facts.items]
    return facts


async def ended_in_organisation(
    session: AsyncSession, org_id: str, start: datetime, end: datetime
) -> Counter[tuple[str, str]]:
    """How the work items of an organisation that ended in `[start, end)` ended, by (ending, origin): the same
    reading as a project's weeks, for an organisation's month (ADR 0383). It is a count for the organisation's
    administrator: marked work items are in it, and those of the personal spaces, so the caller reads in the
    platform's scope."""
    closed = (
        WorkItem.project_id.in_(select(Project.id).where(Project.org_id == org_id)),
        WorkItem.imported.is_(False),
        WorkItem.closed_at >= start,
        WorkItem.closed_at < end,
    )
    items = list(
        (
            await session.execute(
                select(WorkItem)
                .options(
                    load_only(
                        WorkItem.id,
                        WorkItem.project_id,
                        WorkItem.workflow_def_id,
                        WorkItem.state,
                        WorkItem.created_at,
                        WorkItem.closed_at,
                        WorkItem.initiated_by,
                    )
                )
                .where(*closed)
            )
        ).scalars()
    )
    linked = await _findings_linked(session, *closed)
    shapes = await _shapes(session, items)
    moves = await session.execute(
        select(Event.work_item_id, Event.ts, Event.payload)
        .join(WorkItem, WorkItem.id == Event.work_item_id)
        .where(*closed, Event.type == EventType.WORKITEM_STATE_CHANGED, Event.ts >= start)
        .order_by(Event.ts, Event.id)
    )
    histories: dict[str, list[tuple[datetime, Mapping[str, Any]]]] = {}
    for work_item_id, ts, payload in moves.tuples():
        histories.setdefault(str(work_item_id), []).append((_utc(ts), dict(payload or {})))
    ended: Counter[tuple[str, str]] = Counter()
    for item in items:
        fact = _item_facts(item, shapes[item.id], histories.get(item.id, []), linked.get(item.id, 0))
        if fact.ended_as is not None:
            ended[(fact.ended_as, fact.origin)] += 1
    return ended


def _utc(value: datetime) -> datetime:
    stamped = aware(value)
    assert stamped is not None
    return stamped.astimezone(UTC)


def _item_facts(
    item: WorkItem, shape: Shape, history: Sequence[tuple[datetime, Mapping[str, Any]]], linked: int
) -> ItemFacts:
    """How the work item ended, read from its terminal state's declared outcome; stopped is `cancelled`."""
    ended: str | None = None
    closed = aware(item.closed_at)
    if closed is not None:
        stopped = bool(history) and history[-1][1].get("reason") == STOPPED_REASON
        ended = CANCELLED if stopped else shape.ends.get(item.state, CANCELLED)
    delivered_at = None
    if ended == DELIVERED:
        entries = [at for at, move in history if shape.ends.get(str(move.get("to"))) == DELIVERED]
        delivered_at = entries[0] if entries else closed
    return ItemFacts(
        id=item.id,
        created_at=_utc(item.created_at),
        closed_at=_utc(closed) if closed is not None else None,
        origin=origin_of(item.initiated_by, linked),
        ended_as=ended,
        delivered_at=_utc(delivered_at) if delivered_at is not None else None,
    )


def _automatic_steps(
    shape: Shape,
    history: Sequence[tuple[datetime, Mapping[str, Any]]],
    decided: Sequence[tuple[str, datetime]],
) -> list[datetime]:
    """The moves a `when` of the platform made out of a state a person also leaves by: the move matches such a
    step, and no person decided one of that state's human steps since the work item entered it. The move's
    event does not name its transition; the workflow and the requests do (ADR 0347 §5)."""
    found: list[datetime] = []
    entered: datetime | None = None
    for at, move in history:
        source, target = str(move.get("from") or ""), str(move.get("to") or "")
        if (source, target) in shape.automatic:
            people = shape.human_steps.get(source, frozenset())
            by_a_person = any(
                key in people and (entered is None or when >= entered) and when <= at for key, when in decided
            )
            if not by_a_person:
                found.append(at)
        entered = at
    return found


# ───────────────────────── the weeks ─────────────────────────


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def window(now: datetime, weeks: int) -> list[date]:
    """The Mondays of the last `weeks` ISO weeks, the current one last."""
    current = week_start(now.astimezone(UTC).date())
    return [current - timedelta(weeks=back) for back in range(weeks - 1, -1, -1)]


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


def _ratio(numerator: float, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _quantile(values: Sequence[float], share: float) -> float | None:
    """The nearest-rank quantile: the smallest value with at least `share` of the values at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    rank = min(max(1, math.ceil(share * len(ordered))), len(ordered))
    return round(ordered[rank - 1], 2)


def _median(values: Sequence[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    value = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    return round(value, 2)


def summarise(
    facts: Facts, start: datetime, end: datetime, label: str, *, complete: bool
) -> ProjectHealthWeek:
    """One week, or the whole window: every measure over `[start, end)`."""

    def inside(at: datetime | None) -> bool:
        return at is not None and start <= at < end

    items = facts.items.values()
    born = Counter(item.origin for item in items if inside(item.created_at))
    ended = Counter(item.ended_as for item in items if inside(item.closed_at) and item.ended_as)
    delivered = ended[DELIVERED]
    open_at_end = sum(
        1 for item in items if item.created_at < end and (item.closed_at is None or item.closed_at >= end)
    )
    spend_by_origin: dict[str, float] = {}
    for work_item_id, at, usd in facts.spend:
        if inside(at):
            origin = facts.items[work_item_id].origin
            spend_by_origin[origin] = spend_by_origin.get(origin, 0.0) + usd
    spend = sum(spend_by_origin.values())
    runs = [attempt for _, at, attempt in facts.runs if inside(at)]
    retries = sum(1 for attempt in runs if attempt > 1)
    failures = sum(1 for _, at in facts.gate_failures if inside(at))
    decisions = [d for d in facts.decisions if inside(d.at)]
    people = Counter(d.by for d in decisions)
    lead = [
        (item.delivered_at - item.created_at).total_seconds() / 3600
        for item in items
        if item.ended_as == DELIVERED and inside(item.closed_at) and item.delivered_at is not None
    ]
    return ProjectHealthWeek(
        week=label,
        start=start.date(),
        end=end.date(),
        complete=complete,
        born=HealthOrigins(**{origin: born[origin] for origin in ORIGINS}),
        born_total=sum(born.values()),
        ended=HealthEnded(delivered=delivered, declined=ended[DECLINED], cancelled=ended[CANCELLED]),
        open_at_end=open_at_end,
        spend_usd=round(spend, 4),
        spend_by_origin_usd={origin: round(usd, 4) for origin, usd in sorted(spend_by_origin.items())},
        runs=len(runs),
        cost_per_delivered_usd=_ratio(spend, delivered),
        runs_per_delivered=_ratio(len(runs), delivered),
        human_decisions=HealthDecisions(
            total=len(decisions),
            by_kind=dict(sorted(Counter(d.kind for d in decisions).items())),
            per_delivered=_ratio(len(decisions), delivered),
            people=len(people),
            top_person_share=round(people.most_common(1)[0][1] / len(decisions), 4) if decisions else None,
        ),
        platform_decisions=sum(1 for _, at in facts.automatic if inside(at)),
        lead_time=HealthLeadTime(
            median_hours=_median(lead), p90_hours=_quantile(lead, 0.9), sample=len(lead)
        ),
        gate_failures=failures,
        retries=retries,
        gate_failures_per_delivered=_ratio(failures, delivered),
        retries_per_delivered=_ratio(retries, delivered),
    )


def _measures(week: ProjectHealthWeek) -> dict[str, tuple[float, int]]:
    """Each drift measure of a week as (numerator, denominator): a baseline sums them, never averages."""
    ended = week.ended.delivered + week.ended.declined + week.ended.cancelled
    delivered = week.ended.delivered
    return {
        "not_delivered_share": (float(week.ended.declined + week.ended.cancelled), ended),
        "cost_per_delivered_usd": (week.spend_usd, delivered),
        "human_decisions_per_delivered": (float(week.human_decisions.total), delivered),
    }


def drift(weeks: Sequence[ProjectHealthWeek], threshold: float = DRIFT_THRESHOLD) -> list[HealthDrift]:
    """The last complete week against the (up to) four complete weeks before it (ADR 0347 §6). A measure is
    left out when either side has nothing to divide by."""
    complete = [week for week in weeks if week.complete]
    if len(complete) < 2:
        return []
    current, before = complete[-1], complete[-1 - DRIFT_BASELINE_WEEKS : -1]
    now = _measures(current)
    found: list[HealthDrift] = []
    for metric, (numerator, denominator) in now.items():
        sums = [_measures(week)[metric] for week in before]
        base_numerator = sum(n for n, _ in sums)
        base_denominator = sum(d for _, d in sums)
        if not denominator or not base_denominator:
            continue
        value, baseline = numerator / denominator, base_numerator / base_denominator
        change = value / baseline - 1 if baseline else None
        found.append(
            HealthDrift.model_validate(
                {
                    "metric": metric,
                    "week": current.week,
                    "current": round(value, 4),
                    "baseline": round(baseline, 4),
                    "change": round(change, 4) if change is not None else None,
                    "drifting": (change > threshold) if change is not None else value > 0,
                }
            )
        )
    return found


def health_of(facts: Facts, project: str, now: datetime, weeks: int) -> ProjectHealth:
    """The weeks of `facts`, the whole window, and the drift."""
    mondays = window(now, weeks)
    rows: list[ProjectHealthWeek] = []
    for monday in mondays:
        start, end = _midnight(monday), _midnight(monday + timedelta(weeks=1))
        year, number, _ = monday.isocalendar()
        rows.append(summarise(facts, start, end, f"{year}-W{number:02d}", complete=end <= now))
    first, last = _midnight(mondays[0]), _midnight(mondays[-1] + timedelta(weeks=1))
    return ProjectHealth(
        project=project,
        read_at=now,
        weeks=rows,
        overall=summarise(facts, first, last, "all", complete=last <= now),
        withheld=facts.withheld,
        drift_threshold=DRIFT_THRESHOLD,
        drift=drift(rows),
    )


async def project_health(
    session: AsyncSession,
    project: Project,
    principal: Principal,
    *,
    org_slug: str,
    weeks: int = WEEKS_DEFAULT,
    now: datetime | None = None,
) -> ProjectHealth:
    """The project's health over its last `weeks` ISO weeks, as `principal` may read it."""
    weeks = max(1, min(weeks, WEEKS_MAX))
    at = (now or utcnow()).astimezone(UTC)
    start = _midnight(window(at, weeks)[0])
    facts = await load_facts(session, project, principal, start)
    return health_of(facts, f"{org_slug}/{project.slug}", at, weeks)


def origins_in(weeks: Iterable[ProjectHealthWeek]) -> HealthOrigins:
    """The origins of several weeks, summed."""
    total: Counter[str] = Counter()
    for week in weeks:
        total.update(week.born.model_dump())
    return HealthOrigins(**{origin: total[origin] for origin in ORIGINS})
