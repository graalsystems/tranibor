# SPDX-License-Identifier: Apache-2.0
"""An organisation's discussions with assistants, added up per month and group or project (ADR 0359).

A person's detailed usage is theirs alone: this answers totals. It reads the cost ledger's lines of
discussion turns in the platform scope (each is booked in its person's own space) and returns figures only.
A figure about fewer than `MINIMUM_PEOPLE` people is withheld, and so is a month's total that would let it
be computed by subtraction. Groups overlap: two large groups that differ by one person can still be
compared, which this does not prevent."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.placement import SUBSCRIPTION_KIND
from tranibor_core.tool_ledger import IN_FLIGHT

from ..db.models import AgentSessionRecord, CostLedger, Organization, Project, WorkItem
from ..db.session import session_scope
from ..schemas.assistant_usage import AssistantUsage, AssistantUsageCell, UsageDimension
from .org_groups import table_groups_by_user

#: Fewer people than this behind a figure of personal use could name one of them (ADR 0344 §9 too).
MINIMUM_PEOPLE = 5
NONE = "—"
TURN_KINDS = ("model", SUBSCRIPTION_KIND)


@dataclass
class _Sum:
    conversations: set[str] = field(default_factory=set)
    people: set[str] = field(default_factory=set)
    turns: int = 0
    cost_usd: float = 0.0

    def add(self, person: str, conversation: str | None, kind: str, cost: float) -> None:
        self.people.add(person)
        if conversation:
            self.conversations.add(conversation)
        self.turns += kind in TURN_KINDS
        self.cost_usd += cost

    def cell(self, month: str, key: str, *, withheld: bool = False) -> AssistantUsageCell:
        if withheld or len(self.people) < MINIMUM_PEOPLE:
            return AssistantUsageCell(month=month, key=key, withheld=True)
        return AssistantUsageCell(
            month=month,
            key=key,
            conversations=len(self.conversations),
            turns=self.turns,
            people=len(self.people),
            cost_usd=round(self.cost_usd, 6),
        )


def _since(months: int) -> datetime:
    now = utcnow()
    first = now.year * 12 + now.month - months
    return now.replace(
        year=first // 12, month=first % 12 + 1, day=1, hour=0, minute=0, second=0, microsecond=0
    )


async def _projects_about(
    session: AsyncSession, conversations: Iterable[str], unnamed: frozenset[str]
) -> dict[str, str]:
    """`conversation -> slug of the project it is about`, for those about a project or one of its items."""
    ids = sorted(set(conversations))
    if not ids:
        return {}
    about = (
        await session.execute(
            select(AgentSessionRecord.id, AgentSessionRecord.scope_kind, AgentSessionRecord.scope_ref).where(
                AgentSessionRecord.id.in_(ids), AgentSessionRecord.scope_ref.is_not(None)
            )
        )
    ).all()
    items = [ref for _, kind, ref in about if kind == "work_item"]
    rows = await session.execute(select(WorkItem.id, WorkItem.project_id).where(WorkItem.id.in_(items)))
    of_item: dict[str, str] = {item: project for item, project in rows.all()}  # noqa: C416
    wanted = {cid: ref if kind == "project" else of_item.get(ref or "") for cid, kind, ref in about}
    named = await session.execute(
        select(Project.id, Project.slug).where(
            Project.id.in_([p for p in wanted.values() if p and p not in unnamed])
        )
    )
    slugs: dict[str, str] = {project: slug for project, slug in named.all()}  # noqa: C416
    return {cid: slugs[project] for cid, project in wanted.items() if project in slugs}


async def assistant_usage(
    organisation: Organization, by: UsageDimension, months: int, unnamed: frozenset[str] = frozenset()
) -> AssistantUsage:
    """`unnamed`: projects the reader may not know of (ADR 0372). Their discussions count with those about no
    project."""
    async with session_scope(orgs="*") as platform:
        projects = select(Project.id).where(Project.org_id == organisation.id)
        lines = (
            await platform.execute(
                select(
                    CostLedger.ts,
                    CostLedger.user_id,
                    CostLedger.session_id,
                    CostLedger.kind,
                    CostLedger.cost_usd,
                ).where(
                    or_(CostLedger.org_id == organisation.id, CostLedger.project_id.in_(projects)),
                    # A discussion's turns and tool calls: a person, and neither a run nor a code session.
                    CostLedger.user_id.is_not(None),
                    CostLedger.run_id.is_(None),
                    CostLedger.code_session_id.is_(None),
                    CostLedger.imported.is_(False),
                    CostLedger.provider != IN_FLIGHT,
                    CostLedger.ts >= _since(months),
                )
            )
        ).all()
        if by == "group":
            groups = await table_groups_by_user(platform, organisation.id)
            about: dict[str, str] = {}
        else:
            groups = {}
            about = await _projects_about(platform, (line[2] for line in lines if line[2]), unnamed)

    cells: dict[tuple[str, str], _Sum] = defaultdict(_Sum)
    totals: dict[str, _Sum] = defaultdict(_Sum)
    for ts, person, conversation, kind, cost in lines:
        month = f"{ts:%Y-%m}"
        if by == "group":
            keys = sorted(groups.get(person or "") or {NONE})
        else:
            keys = [about.get(conversation or "", NONE)]
        for target in [totals[month], *(cells[month, key] for key in keys)]:
            target.add(person or "", conversation, kind, float(cost or 0.0))

    hidden: dict[str, set[str]] = defaultdict(set)
    for (month, _), cell in cells.items():
        if len(cell.people) < MINIMUM_PEOPLE:
            hidden[month] |= cell.people
    return AssistantUsage(
        by=by,
        minimum_people=MINIMUM_PEOPLE,
        rows=[cell.cell(month, key) for (month, key), cell in sorted(cells.items())],
        totals=[
            total.cell(month, "", withheld=0 < len(hidden[month]) < MINIMUM_PEOPLE)
            for month, total in sorted(totals.items())
        ],
    )
