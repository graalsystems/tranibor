# SPDX-License-Identifier: Apache-2.0
"""The organisation's scheduled automations, as its administrators see and suspend them (S108-03, ADR 0356
§4).

**State only.** For each schedule: its owner, when it runs, the operations its revision names and as whom, the
state of its owner's agreement and of its last run. Never the artifact's name or title, its request, its
script, a parameter's value, a figure, nor the sentences that say why it stopped or started nothing (they may
name a file): content is its owner's (ADR 0295).

**Read in the platform scope, the organisation in the query.** A schedule and a personal space are their
owner's alone under RLS; who may ask (`tools:grant`) is the router's. The recipe, the reads and the agreement
are read through the owner's own doors, as the scheduler reads them.

**Suspended** is apart from what the owner set (`enabled`, `stopped`): `make_again` starts no window and
refuses the owner's gestures on the schedule while it holds; a resume moves `last_window` to the latest past
window, so that nothing is caught up.
"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_core.make import Recipe, tool_names

from ..audit import record as audit
from ..db.models import ArtifactSchedule, Organization, Project, User
from ..db.session import in_platform_scope
from ..deps import Page
from ..errors import ApiError, not_found, unprocessable
from ..keyset import decode_cursor, encode_cursor
from ..rbac import Principal
from ..schemas import PageMeta
from ..schemas.org_automations import (
    OrgAutomation,
    OrgAutomationOwner,
    OrgAutomationPage,
    OrgAutomationWrites,
)
from ..schemas.person_artifacts import AutomationSuspension
from . import (
    automation_delegations,
    automations,
    make_again,
    make_jobs,
    person_artifacts,
    recipe_tools,
    scheduled_reads,
)
from .assistant_tasks import latest_window

#: The order (ADR 0356 §4): what an administrator or its owner holds still, then the next to run, then the
#: schedules their owner turned off.
_HELD: Final = 0
_ON: Final = 1
_OFF: Final = 2
_Key = tuple[int, int, str]
#: How long the pages of one listing keep the order of its first page.
_ORDER_HOLDS: Final = timedelta(days=1)


def _state(found: ArtifactSchedule) -> str:
    if found.suspended_at is not None:
        return "suspended"
    if found.enabled:
        return "on"
    return "stopped" if found.stopped else "off"


def _key(found: ArtifactSchedule, now: datetime) -> _Key:
    state = _state(found)
    if state in ("suspended", "stopped"):
        return (_HELD, 0, found.id)
    upcoming = make_again.next_window(found, now)
    if upcoming is None:
        return (_OFF, 0, found.id)
    return (_ON, int(upcoming.timestamp()), found.id)


def _after(cursor: str) -> tuple[datetime, _Key]:
    values = decode_cursor(cursor)
    if len(values) == 4:
        at, rank, when, row = values
        if (
            isinstance(at, datetime)
            and isinstance(rank, int)
            and isinstance(when, int)
            and isinstance(row, str)
        ):
            return aware(at) or at, (rank, when, row)
    raise unprocessable("invalid cursor: pass back the meta.next_cursor of the previous page")


@dataclass(slots=True)
class _Owner:
    """What every automation of one owner is read with, once per page."""

    user: User
    principal: Principal
    space: Project | None
    reach: dict[str, Any]


async def _owner(
    session: AsyncSession, organisation: Organization, user: User, known: dict[str, _Owner]
) -> _Owner:
    if user.id not in known:
        from ..deps import principal_for_user

        principal = await principal_for_user(session, user, narrow=False)
        space: Project | None = None
        with suppress(ApiError):  # they left the organisation: their space is frozen, nothing of it runs
            space = await recipe_tools.owner_space(session, organisation, user)
        reach = await recipe_tools.owner_reach(session, space, user.id) if space is not None else {}
        known[user.id] = _Owner(user, principal, space, reach)
    return known[user.id]


async def _recipe(session: AsyncSession, owner: _Owner, found: ArtifactSchedule) -> Recipe | None:
    """The recipe of the revision the schedule runs (pinned, else the newest a make wrote), through its
    owner's door; `None` once they no longer hold the artifact."""
    try:
        head = await person_artifacts.owned_head(session, owner.principal, found.artifact_id)
    except ApiError:
        return None
    made = (
        await person_artifacts.made_revision(session, head)
        if found.version is None
        else await person_artifacts.made_revision_at(session, head, found.version)
    )
    return make_jobs.recipe_of(made) if made is not None else None


def _writes(owner: _Owner, recipe: Recipe) -> list[OrgAutomationWrites]:
    proposed: dict[str, list[str]] = {}
    for name in tool_names(list(recipe.tools)):
        tool = owner.reach.get(name)
        if tool is not None and tool.is_write:
            proposed.setdefault(tool.connector.name, []).append(tool.operation.name)
    return [
        OrgAutomationWrites(connector=connector, operations=sorted(operations))
        for connector, operations in sorted(proposed.items())
    ]


async def _views(
    session: AsyncSession, organisation: Organization, rows: list[tuple[ArtifactSchedule, User]]
) -> list[OrgAutomation]:
    """The rows as an administrator reads them, under the platform scope."""
    now = utcnow()
    states = await automations.last_run_states(session, [found for found, _ in rows])
    owners: dict[str, _Owner] = {}
    shown: list[OrgAutomation] = []
    for found, user in rows:
        state = _state(found)
        view = OrgAutomation(
            id=found.artifact_id,
            owner=OrgAutomationOwner(id=user.id, email=user.email, display_name=user.display_name or None),
            cron=found.cron,
            timezone=found.timezone,
            state=state,
            suspended=(
                AutomationSuspension(
                    at=found.suspended_at, reason=found.suspended_reason or "", by=found.suspended_by
                )
                if found.suspended_at is not None
                else None
            ),
            agreement="none",
            next_run_at=make_again.next_window(found, now) if state == "on" else None,
            last_run_at=found.last_run_at,
            last_run_state=states.get(found.id),
        )
        owner = await _owner(session, organisation, user, owners)
        recipe = await _recipe(session, owner, found)
        if recipe is not None:
            view.writes = _writes(owner, recipe)
            if not recipe.tools:
                view.agreement = "not_needed"
            else:
                try:
                    agreed = await automation_delegations.state(session, owner.principal, found.artifact_id)
                except ApiError:  # the assistant is gone: nothing is read, and no agreement holds
                    if owner.space is not None:
                        view.refused_reads = await scheduled_reads.refused_reads(
                            session, owner.space, tool_names(list(recipe.tools))
                        )
                else:
                    view.reads = agreed.reads
                    view.refused_reads = agreed.refused_reads
                    view.agreement = agreed.state
                    view.agreement_ends_at = agreed.expires_at
        shown.append(view)
    return shown


def _of_organisation(organisation: Organization) -> Any:
    return (
        select(ArtifactSchedule, User)
        .join(User, User.id == ArtifactSchedule.owner_user_id)
        .where(ArtifactSchedule.org_id == organisation.id)
    )


async def listing(session: AsyncSession, organisation: Organization, page: Page) -> OrgAutomationPage:
    """One page of the organisation's scheduled automations. The next run is computed from the cron, so the
    order is built here over the organisation's schedules and cut after the cursor's key (ADR 0206); only the
    page's rows are read further. The cursor also holds the instant the first page was read at, and every page
    is ordered as of that instant: a schedule whose window passes between two pages is not listed twice."""
    after: _Key | None = None
    ordered_at = now = utcnow()
    if page.cursor:
        first_read_at, after = _after(page.cursor)
        if now - _ORDER_HOLDS <= first_read_at <= now:
            ordered_at = first_read_at
    async with in_platform_scope(session):
        rows = (await session.execute(_of_organisation(organisation))).tuples().all()
        keyed = sorted((_key(found, ordered_at), found, user) for found, user in rows)
        remaining = [row for row in keyed if after is None or row[0] > after]
        window = remaining[: page.limit]
        with recipe_tools.reach_read_once():
            items = await _views(session, organisation, [(found, user) for _, found, user in window])
    has_more = len(remaining) > page.limit
    following = encode_cursor(ordered_at, *window[-1][0]) if has_more else None
    return OrgAutomationPage(items=items, meta=PageMeta(next_cursor=following, has_more=has_more))


async def _one(
    session: AsyncSession, organisation: Organization, artifact_id: str
) -> tuple[ArtifactSchedule, User]:
    """The schedule of the artifact in this organisation; 404 otherwise, another organisation's included."""
    row = (
        (
            await session.execute(
                _of_organisation(organisation).where(ArtifactSchedule.artifact_id == artifact_id)
            )
        )
        .tuples()
        .one_or_none()
    )
    if row is None:
        raise not_found("Automation", artifact_id)
    return row


async def suspend(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    artifact_id: str,
    reason: str,
) -> OrgAutomation:
    """An administrator suspends a member's automation, saying why (idempotent): its owner is told in person,
    once."""
    now = utcnow()
    async with in_platform_scope(session):
        found, user = await _one(session, organisation, artifact_id)
        # One conditional update: of two gestures at once, one suspends, tells and is audited.
        claimed = await session.execute(
            update(ArtifactSchedule)
            .where(ArtifactSchedule.id == found.id, ArtifactSchedule.suspended_at.is_(None))
            .values(suspended_at=now, suspended_by=principal.email, suspended_reason=reason)
            .execution_options(synchronize_session=False)
        )
        await session.refresh(found)
        if claimed.rowcount:  # type: ignore[attr-defined]
            await audit(
                session,
                principal,
                "automation.suspended",
                org_id=organisation.id,
                target_type="artifact",
                target_id=found.artifact_id,
                reason=reason,
            )
            await automations.tell_suspension(session, found, now)
        (view,) = await _views(session, organisation, [(found, user)])
    return view


async def resume(
    session: AsyncSession, principal: Principal, organisation: Organization, artifact_id: str
) -> OrgAutomation:
    """An administrator lifts a suspension (idempotent): the schedule goes on from its next window."""
    async with in_platform_scope(session):
        found, user = await _one(session, organisation, artifact_id)
        since, reason = found.suspended_at, found.suspended_reason
        if since is not None:
            values: dict[str, Any] = {"suspended_at": None, "suspended_by": None, "suspended_reason": None}
            window = latest_window(found.cron, found.timezone, utcnow())
            if window is not None:
                values["last_window"] = make_again.stamp(window)  # what passed while suspended never runs
            claimed = await session.execute(
                update(ArtifactSchedule)
                .where(ArtifactSchedule.id == found.id, ArtifactSchedule.suspended_at.is_not(None))
                .values(**values)
                .execution_options(synchronize_session=False)
            )
            await session.refresh(found)
            if claimed.rowcount:  # type: ignore[attr-defined]
                await audit(
                    session,
                    principal,
                    "automation.resumed",
                    org_id=organisation.id,
                    target_type="artifact",
                    target_id=found.artifact_id,
                    reason=reason,
                )
                await automations.tell_suspension(session, found, since)
        (view,) = await _views(session, organisation, [(found, user)])
    return view
