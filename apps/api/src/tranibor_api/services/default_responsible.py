# SPDX-License-Identifier: Apache-2.0
"""An open work item of a shared project always has a responsible person (ADR 0403, amending ADR 0247).

When nobody is named, the project's own rule names someone, and only offers: the person still accepts from
their own session (ADR 0247 §2). The rule is the project's `responsibility` section (`ResponsibilityConfig`):

- **the tech lead** (`tech_lead`): the `project_owner` or `org_admin` the project names, else its
  longest-standing `project_owner`, else the organisation's longest-standing `org_admin` (the order of ADR
  0252 §3). It is worked out on every read, so a tech lead who leaves has a successor in the same
  transaction and nothing has to be rewritten;
- **the maintainers in turn** (`maintainers_in_turn`): the project's `project_owner`s and `approver`s, the one
  who holds the fewest open work items of the project first, then the one named the longest ago. The choice is
  made under the project's row lock, so two births at once never read the same count.

What is refused, released, left by someone who leaves, or not accepted in time goes to the tech lead. `sweep`
is the loop's: it gives the open items nobody holds (those of before this rule, or born while nobody could
hold them) and moves the offers that waited longer than the project allows. A space's items stay its owner's
(ADR 0348 §9), and the work items of evaluations, trials and demonstrations are never given.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Final

import structlog
from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role
from tranibor_contracts.project import ResponsibilityConfig
from tranibor_core import utcnow
from tranibor_core.domain import TRIAL_STATE

from ..db.models import Membership, Project, User, WorkItem, WorkItemResponsibility
from ..db.session import in_platform_scope
from ..errors import unprocessable
from .offered_by_default import SOURCE
from .responsibility import SYSTEM, lock_memberships, why_not_hold, write_holder
from .spaces import capabilities, listed

log = structlog.get_logger(__name__)

BIRTH: Final = "birth"
GIVEN: Final = "default"
EXPIRED: Final = "expire"
NOT_ACCEPTED_IN_TIME: Final = "not_accepted_in_time"
#: The roles of a project's maintainers.
MAINTAINERS: Final = (str(Role.PROJECT_OWNER), str(Role.APPROVER))
#: How often a replica sweeps.
EVERY: Final = timedelta(minutes=10)
#: How many work items one transaction of the sweep gives.
BATCH: Final = 100
_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
_last_sweep: datetime | None = None


def rule_of(project: Project) -> ResponsibilityConfig:
    """The project's rule; the defaults for a project that never chose."""
    return ResponsibilityConfig.model_validate((project.config or {}).get("responsibility") or {})


async def people_of(session: AsyncSession, project: Project) -> list[tuple[str, str, str]]:
    """The people (never a machine account) who hold a role in the project, or administer its organisation:
    their id, address and role, the project's first, each kind by the oldest membership."""
    rows = await session.execute(
        select(Membership.user_id, User.email, Membership.role)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.org_id == project.org_id,
            User.is_service.is_(False),
            or_(
                and_(Membership.project_id == project.id, Membership.role.in_(MAINTAINERS)),
                and_(Membership.project_id.is_(None), Membership.role == str(Role.ORG_ADMIN)),
            ),
        )
        .order_by(Membership.project_id.is_(None), Membership.created_at, Membership.id)
    )
    return [(str(user_id), str(email), str(role)) for user_id, email, role in rows.all()]


async def leads(session: AsyncSession, project: Project) -> list[tuple[str, str]]:
    """Who may be the project's tech lead, in order: the one the project names, its `project_owner`s, the
    organisation's `org_admin`s. Id and address; each person once."""
    async with in_platform_scope(session):
        people = await people_of(session, project)
    ordered: dict[str, str] = {}
    for wanted in (Role.PROJECT_OWNER, Role.ORG_ADMIN):
        for user_id, email, role in people:
            if role == str(wanted):
                ordered.setdefault(user_id, email)
    named = (rule_of(project).tech_lead or "").strip().lower()
    return sorted(ordered.items(), key=lambda who: who[1].lower() != named)  # stable: the order is kept


async def refuse_tech_lead(session: AsyncSession, project: Project, email: str) -> None:
    """422 when `email` names nobody who may be the project's tech lead: a setting that would be passed over
    in silence is refused as it is written."""
    if email.strip().lower() not in {address.lower() for _user_id, address in await leads(session, project)}:
        raise unprocessable(
            f"`{email}` cannot be the tech lead: they are neither a project_owner of this project nor an "
            "administrator of the organisation"
        )


async def unheld(session: AsyncSession, project: Project) -> int:
    """How many open work items of the project nobody holds."""
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(WorkItem)
                .where(
                    WorkItem.project_id == project.id,
                    WorkItem.responsible_user_id.is_(None),
                    *_open_and_given(),
                )
            )
        ).scalar_one()
    )


async def _first_who_may(
    session: AsyncSession, project: Project, item: WorkItem | None, people: list[str], *, lock: bool
) -> str | None:
    for user_id in people:
        if lock:
            await lock_memberships(session, user_id, project.org_id)
        if await why_not_hold(session, project, item, user_id) is None:
            return user_id
    return None


async def tech_lead(
    session: AsyncSession, project: Project, item: WorkItem | None = None, *, lock: bool = True
) -> str | None:
    """Who answers for the project's work items: the first of `leads` who may hold `item` (ADR 0247 §3: a base
    none of them reads leaves nobody). `None` in a space. `lock` keeps the membership read from ending before
    the caller's write commits; a caller that is itself ending memberships does not take it."""
    if not capabilities(project).members:
        return None
    people = [user_id for user_id, _email in await leads(session, project)]
    return await _first_who_may(session, project, item, people, lock=lock)


async def _maintainers_in_turn(session: AsyncSession, project: Project) -> list[str]:
    """The project's maintainers, the next to be named first. The project's row is locked until the
    transaction ends (`FOR NO KEY UPDATE`, which the foreign keys of an insert do not wait for)."""
    await session.execute(select(Project.id).where(Project.id == project.id).with_for_update(key_share=True))
    async with in_platform_scope(session):
        people = await people_of(session, project)
        order = list(dict.fromkeys(user_id for user_id, _email, role in people if role in MAINTAINERS))
        held = await session.execute(
            select(WorkItem.responsible_user_id, func.count())
            .where(
                WorkItem.project_id == project.id,
                WorkItem.closed_at.is_(None),
                WorkItem.responsible_user_id.in_(order),
            )
            .group_by(WorkItem.responsible_user_id)
        )
        named = await session.execute(
            select(WorkItemResponsibility.to_user_id, func.max(WorkItemResponsibility.at))
            .where(
                WorkItemResponsibility.project_id == project.id,
                WorkItemResponsibility.source == SOURCE,
                WorkItemResponsibility.to_user_id.in_(order),
            )
            .group_by(WorkItemResponsibility.to_user_id)
        )
    count = {str(user_id): int(n) for user_id, n in held.all()}
    last = {str(user_id): at for user_id, at in named.all()}
    return sorted(order, key=lambda who: (count.get(who, 0), last.get(who, _EPOCH), order.index(who)))


async def holder_by_default(session: AsyncSession, project: Project, item: WorkItem) -> str | None:
    """Who the project's rule names for `item`, or `None` when nobody may hold it."""
    if not capabilities(project).members:
        return None
    if rule_of(project).rule == "maintainers_in_turn":
        people = await _maintainers_in_turn(session, project)
        found = await _first_who_may(session, project, item, people, lock=True)
        if found is not None:
            return found
    return await tech_lead(session, project, item)


def _never_given(item: WorkItem) -> bool:
    """A trial's and an evaluation's work items are the platform's own; a closed one keeps what it has."""
    return item.closed_at is not None or item.state == TRIAL_STATE or item.created_by == "eval"


async def give_by_default(
    session: AsyncSession, project: Project, item: WorkItem, *, gesture: str = BIRTH
) -> str | None:
    """Offer `item` to whoever the project's rule names, when nobody holds it. Returns who, or `None`: it
    has a holder, it is never given, or nobody may hold it (logged, and listed by the project's readiness)."""
    if item.responsible_user_id is not None or _never_given(item) or not capabilities(project).members:
        return None
    await session.flush()  # the rule counts what this transaction already gave
    who = await holder_by_default(session, project, item)
    if who is None:
        log.info("work item without a responsible person: nobody may hold it", work_item=item.id)
        return None
    written = await write_holder(
        session,
        project,
        item,
        to=who,
        state="offered",
        source=SOURCE,
        gesture=gesture,
        reason=None,
        actor=None,
        by=None,
        via=SYSTEM,
    )
    return who if written else None


# ───────────────────────────────── the sweep ─────────────────────────────────


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def _open_and_given() -> tuple[ColumnElement[bool], ...]:
    """What `_never_given` says, as a clause."""
    return (
        WorkItem.closed_at.is_(None),
        WorkItem.state != TRIAL_STATE,
        or_(WorkItem.created_by.is_(None), WorkItem.created_by != "eval"),
    )


def _to_look_at(now: datetime) -> tuple[ColumnElement[bool], ...]:
    """Open work items nobody holds, or offered for longer than the shortest delay a project may set."""
    return (
        *_open_and_given(),
        or_(
            WorkItem.responsible_user_id.is_(None),
            and_(
                WorkItem.responsible_state == "offered",
                WorkItem.responsible_since <= now - timedelta(hours=1),
            ),
        ),
    )


async def _due(session: AsyncSession, project: Project, now: datetime) -> list[str]:
    """The project's open work items nobody holds, and those offered for too long to someone else than its
    tech lead, whose own offers do not expire; the oldest first."""
    if not capabilities(project).members:
        return []
    late = now - timedelta(hours=rule_of(project).accept_within_hours)
    waited = [WorkItem.responsible_state == "offered", WorkItem.responsible_since <= late]
    lead = await tech_lead(session, project, lock=False)
    if lead is not None:
        waited.append(WorkItem.responsible_user_id != lead)
    found = await session.execute(
        select(WorkItem.id)
        .where(
            WorkItem.project_id == project.id,
            *_open_and_given(),
            or_(WorkItem.responsible_user_id.is_(None), and_(*waited)),
        )
        .order_by(WorkItem.created_at, WorkItem.id)
    )
    return [str(item_id) for item_id in found.scalars()]


async def _sweep_some(
    session: AsyncSession, project: Project, now: datetime, ids: list[str]
) -> dict[str, int]:
    """What nobody holds is given, what waited too long goes to the tech lead. Each item is read again: a
    person may have taken it since `_due`."""
    done = {"given": 0, "expired": 0}
    late = now - timedelta(hours=rule_of(project).accept_within_hours)
    items = await session.execute(
        select(WorkItem).where(WorkItem.id.in_(ids)).order_by(WorkItem.created_at, WorkItem.id)
    )
    for item in items.scalars().all():
        if _never_given(item) or item.responsible_state == "accepted":
            continue
        if item.responsible_user_id is None:
            done["given"] += await give_by_default(session, project, item, gesture=GIVEN) is not None
            continue
        since = item.responsible_since
        if since is None or _aware(since) > late:
            continue
        to = await tech_lead(session, project, item)
        if to is None or to == item.responsible_user_id:
            continue
        done["expired"] += await write_holder(
            session,
            project,
            item,
            to=to,
            state="offered",
            source=SOURCE,
            gesture=EXPIRED,
            reason=NOT_ACCEPTED_IN_TIME,
            actor=None,
            by=None,
            via=SYSTEM,
        )
    return done


async def sweep(now: datetime | None = None) -> dict[str, int]:
    """Every shared project that is not archived, `BATCH` work items per transaction, so that a long list
    holds no lock for long: a project that fails is logged and left for the next pass, never the others. Two
    replicas at once write once (`write_holder`)."""
    from ..db.session import ALL_ORGS, session_scope

    moment = now or utcnow()
    async with session_scope(orgs=ALL_ORGS) as session:
        found = await session.execute(
            select(Project.id)
            .where(
                listed(),
                Project.status != "archived",
                select(WorkItem.id).where(WorkItem.project_id == Project.id, *_to_look_at(moment)).exists(),
            )
            .order_by(Project.id)
        )
        ids = [str(project_id) for project_id in found.scalars()]
    total = {"given": 0, "expired": 0}
    for project_id in ids:
        try:
            async with session_scope(orgs=ALL_ORGS) as session:
                project = await session.get(Project, project_id)
                if project is None:
                    continue
                ids_due = await _due(session, project, moment)
            for start in range(0, len(ids_due), BATCH):
                async with session_scope(orgs=ALL_ORGS) as session:
                    project = await session.get(Project, project_id)
                    if project is None:
                        break
                    done = await _sweep_some(session, project, moment, ids_due[start : start + BATCH])
                total = {name: total[name] + done[name] for name in total}
        except Exception as error:
            log.warning("responsible.sweep_failed", project=project_id, error=str(error)[:200])
            continue
    if any(total.values()):
        log.info("responsible.swept", **total)
    return total


async def sweep_when_due(*, now: datetime | None = None) -> dict[str, int] | None:
    """The task loop's call: a sweep at most once per `EVERY` in this replica."""
    global _last_sweep  # noqa: PLW0603 - the replica's own clock of its last sweep
    moment = now or utcnow()
    if _last_sweep is not None and moment - _last_sweep < EVERY:
        return None
    _last_sweep = moment
    return await sweep(moment)


def forget_the_last_sweep() -> None:
    """For a test: the next `sweep_when_due` sweeps."""
    global _last_sweep  # noqa: PLW0603
    _last_sweep = None
