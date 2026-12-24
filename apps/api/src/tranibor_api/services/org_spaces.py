# SPDX-License-Identifier: Apache-2.0
"""What an administrator sees of the organisation's spaces (ADR 0348 §7, S105-06): counts, and no one else's
amount (ADR 0344 §9).

Row-level security shows a space to its owner only (ADR 0134), so an administrator who owns none of them
would read nothing: every query here runs in the platform scope, and every one of them returns a sum, a
count or a date, never a row of a space's content (a title, a discussion, a run, a file or an output).

A space is `active` while its owner holds a membership of the organisation and `frozen` once they left it
(ADR 0348 §10): `spaces.owner_is_member`, the one definition.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.tool_ledger import IN_FLIGHT

from ..db.models import (
    ArtifactSchedule,
    CostLedger,
    EventRule,
    Project,
    TaskSubscription,
    User,
    WorkItem,
)
from ..db.session import in_platform_scope
from ..deps import Page
from ..keyset import keyset_page
from ..schemas.spaces import OrgSpace, OrgSpacePage, SpaceOwner
from .budgets import start_of_month
from .space_policy import policy_of
from .spaces import owner_is_member, spaces_only


async def list_spaces(
    session: AsyncSession,
    org_id: str,
    page: Page,
    *,
    reader: str,
    state: str | None = None,
    q: str | None = None,
) -> OrgSpacePage:
    """One page of the organisation's spaces, ordered by their owner's e-mail then id; `q` matches a
    substring of the e-mail or the display name, `state` keeps the active or the frozen ones. What a space
    spent is given on `reader`'s own row only: personal use is named to its person alone (ADR 0344 §9)."""
    member = owner_is_member()
    query = (
        select(Project.id, User.id, User.email, User.display_name, member.label("member"))
        .join(User, User.id == Project.owner_user_id)
        .where(Project.org_id == org_id, spaces_only())
    )
    if q:
        pattern = f"%{q.lower()}%"
        query = query.where(
            or_(func.lower(User.email).like(pattern), func.lower(User.display_name).like(pattern))
        )
    if state == "active":
        query = query.where(member)
    elif state == "frozen":
        query = query.where(~member)
    async with in_platform_scope(session):
        rows, meta = await keyset_page(
            session, query, sort=User.email, tiebreak=User.id, page=page, descending=False, rows=True
        )
        ids = [str(row[0]) for row in rows]
        spent = await _month_spent(session, ids)
        automations = await _automations_active(session, org_id, [str(row[1]) for row in rows])
        last = await _last_activity(session, ids)
    cap = (await policy_of(session, org_id)).month_cap_usd
    return OrgSpacePage(
        items=[
            OrgSpace(
                user=SpaceOwner(id=str(user_id), display_name=str(name or email), email=str(email)),
                state="active" if is_member else "frozen",
                month_spent_usd=round(max(0.0, spent.get(str(space_id), 0.0)), 6)
                if str(user_id) == reader
                else None,
                month_cap_usd=cap,
                automations_active=automations.get(str(user_id), 0),
                last_activity_at=last.get(str(space_id)),
            )
            for space_id, user_id, email, name, is_member in rows
        ],
        meta=meta,
    )


async def _month_spent(session: AsyncSession, space_ids: list[str]) -> dict[str, float]:
    """What each space spent since the first of the month (UTC), every line of its ledger, as the cap counts
    it (`space_policy.month_spent`)."""
    if not space_ids:
        return {}
    rows = await session.execute(
        select(CostLedger.project_id, func.coalesce(func.sum(CostLedger.cost_usd), 0.0))
        .where(
            CostLedger.project_id.in_(space_ids),
            CostLedger.ts >= start_of_month(),
            CostLedger.imported.is_(False),
            CostLedger.provider != IN_FLIGHT,
        )
        .group_by(CostLedger.project_id)
    )
    return {str(space): float(total or 0.0) for space, total in rows.all()}


async def _automations_active(session: AsyncSession, org_id: str, user_ids: list[str]) -> dict[str, int]:
    """What runs in each person's name in the organisation and is switched on: their recipes' schedules
    (ADR 0334), task subscriptions (ADR 0137) and event rules (ADR 0273)."""
    counts: dict[str, int] = {}
    if not user_ids:
        return counts
    for owner, enabled, org in (
        (ArtifactSchedule.owner_user_id, ArtifactSchedule.enabled, ArtifactSchedule.org_id),
        (TaskSubscription.user_id, TaskSubscription.enabled, TaskSubscription.org_id),
        (EventRule.user_id, EventRule.enabled, EventRule.org_id),
    ):
        rows = await session.execute(
            select(owner, func.count())
            .where(owner.in_(user_ids), org == org_id, enabled.is_(True))
            .group_by(owner)
        )
        for user_id, n in rows.all():
            counts[str(user_id)] = counts.get(str(user_id), 0) + int(n)
    return counts


async def _last_activity(session: AsyncSession, space_ids: list[str]) -> dict[str, datetime]:
    """When each space was last used: its last ledger line (a turn, a run's spend) or the last change of one
    of its work items."""
    last: dict[str, datetime] = {}
    if not space_ids:
        return last
    for project, moment in (
        (CostLedger.project_id, CostLedger.ts),
        (WorkItem.project_id, WorkItem.updated_at),
    ):
        rows = await session.execute(
            select(project, func.max(moment)).where(project.in_(space_ids)).group_by(project)
        )
        for space, at in rows.all():
            if at is None:
                continue
            # SQLite hands back naive datetimes, in UTC.
            when = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
            if str(space) not in last or when > last[str(space)]:
                last[str(space)] = when
    return last
