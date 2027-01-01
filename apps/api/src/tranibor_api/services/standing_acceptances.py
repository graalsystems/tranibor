# SPDX-License-Identifier: Apache-2.0
"""A person accepts in advance the work items given to them (ADR 0404, amending ADR 0247 §2).

Only the person accepts a work item, in their own session. An agreement is that gesture made once, for later:
given by the person alone, from their own session freshly signed in, for one project or for every project of
the organisation they are a maintainer of, for 90 days at most, and revoked at once.

`accept_if_agreed` is called by whatever has just offered a work item to someone. It accepts for them when an
agreement of theirs covers it *now*: in force, whose person is still a maintainer of the project (`leads` and
maintainers of ADR 0403), for an item opened by someone the agreement and the project both admit, under its
number of open items. Anything else leaves the offer as it is.

**What it lends is less than an acceptance by hand** (`by_hand`): the run keeps its initiator's rights and
never goes to the person's machine. Their lent subscription serves it when a maintainer opened the item
(`who_carries`), which is what the product owner decided on 2026-12-31. Accepting by hand, later, lends the
rest.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role
from tranibor_core import utcnow

from ..audit import record
from ..db.models import Organization, Project, StandingAcceptance, User, WorkItem
from ..db.models.standing_acceptances import STANDING_OPENERS
from ..db.session import in_platform_scope
from ..decision_session import require_person_session
from ..errors import not_found, unprocessable
from ..freshness import require_fresh_authentication
from ..rbac import Principal
from .default_responsible import MAINTAINERS, rule_of
from .definitions import work_item_workflow
from .spaces import capabilities, listed

log = structlog.get_logger(__name__)

MINE, MAINTAINER, MEMBER = STANDING_OPENERS
#: What a project admits when it admits none (`ResponsibilityConfig.standing_acceptance`).
NONE: Final = "none"
#: Whose work items the person's lent subscription serves under an agreement (ADR 0404 §4).
SUBSCRIPTION_SERVES: Final = (MINE, MAINTAINER)
FRESH_MINUTES: Final = 10
GIVING: Final = "accepting work items in advance"
ENDING: Final = "ending an agreement to accept work items in advance"
_RESPONSIBLE: Final = "work_item.responsible"


def aware(at: datetime) -> datetime:
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


def by_hand(item: WorkItem) -> bool:
    """The person accepted the work item themself, not through an agreement: what their rights and their
    machine are lent on."""
    return item.responsible_state == "accepted" and item.responsible_agreement_id is None


# ───────────────────────────── what an agreement covers ─────────────────────────────


async def is_maintainer(session: AsyncSession, project: Project, user_id: str) -> bool:
    """A `project_owner` or an `approver` of the project, or an `org_admin` of its organisation."""
    from .default_responsible import people_of

    async with in_platform_scope(session):
        people = await people_of(session, project)
    return any(who == user_id and role in (*MAINTAINERS, str(Role.ORG_ADMIN)) for who, _, role in people)


async def opener_of(session: AsyncSession, project: Project, item: WorkItem, user_id: str) -> str | None:
    """Who opened the work item, seen from `user_id`: `mine`, `maintainers`, `members`, or `None` when no
    member did. Read from `initiated_by`, which the door wrote from the caller it had authenticated, following
    fan-out parents; never from the reporter, nor from anything the item says."""
    from ..knowledge.on_behalf import PERSON_KINDS, acts_for

    kind = (item.initiated_by or "").partition(":")[0]
    if kind not in (*PERSON_KINDS, "work_item"):
        return None
    ref = (await acts_for(session, project.org_id, project.id, item.initiated_by, item.documents)).ref or ""
    how, _, opener = ref.partition(":")
    if how != "initiator" or not opener:
        return None
    if opener == user_id:
        return MINE
    if await is_maintainer(session, project, opener):
        return MAINTAINER
    from .responsibility import why_not_hold

    # A member of the project, as the memberships are now: someone who may hold its work items.
    return MEMBER if await why_not_hold(session, project, None, opener) is None else None


def _admits(widest: str, opener: str) -> bool:
    return widest != NONE and STANDING_OPENERS.index(opener) <= STANDING_OPENERS.index(widest)


def _names_the_responsible(value: Any) -> bool:
    if isinstance(value, str):
        return _RESPONSIBLE in value
    return isinstance(value, list) and any(_names_the_responsible(each) for each in value)


def excludes_the_responsible(document: Any) -> bool:
    """The workflow keeps the responsible person from approving something: accepting for them could leave
    nobody to approve it, so the person decides."""
    if isinstance(document, dict):
        return any(
            (key == "excluded" and _names_the_responsible(value)) or excludes_the_responsible(value)
            for key, value in document.items()
        )
    return isinstance(document, list) and any(excludes_the_responsible(each) for each in document)


async def _in_force(session: AsyncSession, project: Project, user_id: str) -> StandingAcceptance | None:
    """The person's agreement for the project, else the one for all of theirs. Its row is locked until the
    transaction ends, so that two items offered at once are counted one after the other and a revocation
    that came first is seen."""
    rows = (
        (
            await session.execute(
                select(StandingAcceptance)
                .where(
                    StandingAcceptance.org_id == project.org_id,
                    StandingAcceptance.user_id == user_id,
                    StandingAcceptance.revoked_at.is_(None),
                    StandingAcceptance.expires_at > utcnow(),
                    (StandingAcceptance.project_id == project.id) | StandingAcceptance.project_id.is_(None),
                )
                .order_by(StandingAcceptance.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    own = [row for row in rows if row.project_id == project.id]
    return next(iter(own or rows), None)


async def open_items(session: AsyncSession, org_id: str, user_id: str) -> int:
    """How many open work items the person holds through an agreement, whichever, in the organisation."""
    found = await session.execute(
        select(func.count())
        .select_from(WorkItem)
        .join(Project, Project.id == WorkItem.project_id)
        .where(
            Project.org_id == org_id,
            WorkItem.responsible_user_id == user_id,
            WorkItem.responsible_agreement_id.is_not(None),
            WorkItem.closed_at.is_(None),
        )
    )
    return int(found.scalar_one())


async def accept_if_agreed(
    session: AsyncSession, project: Project, item: WorkItem, *, let_go_by: str | None = None
) -> bool:
    """Accept `item` for the person it has just been offered to, when an agreement of theirs covers it.
    `let_go_by`: who let the item go in the same change; what a person has just let go is not accepted for
    them again."""
    who = item.responsible_user_id
    if who is None or who == let_go_by or item.responsible_state != "offered" or item.closed_at is not None:
        return False
    if not capabilities(project).members:
        return False
    agreement = await _in_force(session, project, who)
    if agreement is None:
        return False
    refused = await _why_not(session, project, item, agreement)
    if refused is not None:
        log.info("offer not accepted in advance", work_item=item.id, agreement=agreement.id, why=refused)
        return False
    from .responsibility import SYSTEM, write_holder

    return await write_holder(
        session,
        project,
        item,
        to=who,
        state="accepted",
        source=item.responsible_source,
        gesture="accept",
        reason=None,
        actor=None,
        by=None,
        via=SYSTEM,
        agreement=agreement.id,
    )


async def _why_not(
    session: AsyncSession, project: Project, item: WorkItem, agreement: StandingAcceptance
) -> str | None:
    who = agreement.user_id
    opener = await opener_of(session, project, item, who)
    if opener is None or not _admits(agreement.openers, opener):
        return "opened_by_someone_else"
    if not _admits(rule_of(project).standing_acceptance, opener):
        return "not_admitted_by_the_project"
    if not await is_maintainer(session, project, who):
        return "no_longer_a_maintainer"
    if await open_items(session, project.org_id, who) >= agreement.max_open:
        return "too_many_open"
    workflow = await work_item_workflow(session, item)
    if workflow is not None and excludes_the_responsible(workflow.json_doc):
        return "excluded_from_an_approval"
    return None


async def who_carries(session: AsyncSession, project: Project, item: WorkItem) -> User | None:
    """The person who holds `item` through an agreement and whose lent subscription may serve it: they still
    may hold it, and they or a maintainer of the project opened it, as the memberships are now. `None` for an
    item accepted by hand: `accepted_holder` answers for it."""
    from .responsibility import why_not_hold

    who = item.responsible_user_id
    if who is None or item.responsible_state != "accepted" or by_hand(item):
        return None
    if await why_not_hold(session, project, item, who) is not None:
        return None
    if await opener_of(session, project, item, who) not in SUBSCRIPTION_SERVES:
        return None
    return await session.get(User, who)


# ───────────────────────────── the person's agreements ─────────────────────────────


@dataclass(frozen=True, slots=True)
class Agreed:
    row: StandingAcceptance
    project: Project | None
    #: `None` while it is in force; else `revoked`, `expired` or `not_a_maintainer`.
    ended: str | None


async def own_organisation(session: AsyncSession, principal: Principal, org: str) -> Organization:
    from .organisations import organisation_by_slug

    if org not in principal.org_roles:
        raise not_found("Organisation", org)
    return await organisation_by_slug(session, org)


async def maintained(session: AsyncSession, organisation: Organization, user_id: str) -> list[Project]:
    """The organisation's projects the person is a maintainer of, by slug; never a personal space, whose
    items are its owner's already."""
    rows = await session.execute(
        select(Project)
        .where(Project.org_id == organisation.id, Project.status != "archived", listed())
        .order_by(Project.slug)
    )
    return [row for row in rows.scalars().all() if await is_maintainer(session, row, user_id)]


async def mine(session: AsyncSession, principal: Principal, organisation: Organization) -> list[Agreed]:
    """The person's agreements that were not revoked, the latest first."""
    rows = await session.execute(
        select(StandingAcceptance, Project)
        .outerjoin(Project, Project.id == StandingAcceptance.project_id)
        .where(
            StandingAcceptance.org_id == organisation.id,
            StandingAcceptance.user_id == principal.user_id,
            StandingAcceptance.revoked_at.is_(None),
        )
        .order_by(StandingAcceptance.given_at.desc(), StandingAcceptance.id)
    )
    return [await _seen(session, organisation, row, project) for row, project in rows.tuples().all()]


async def _seen(
    session: AsyncSession, organisation: Organization, row: StandingAcceptance, project: Project | None
) -> Agreed:
    ended = None
    if row.revoked_at is not None:
        ended = "revoked"
    elif aware(row.expires_at) <= utcnow():
        ended = "expired"
    elif project is not None:
        ended = None if await is_maintainer(session, project, row.user_id) else "not_a_maintainer"
    elif not await maintained(session, organisation, row.user_id):
        ended = "not_a_maintainer"
    return Agreed(row, project, ended)


async def give(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    *,
    project_slug: str | None,
    openers: str,
    max_open: int,
    days: int,
) -> Agreed:
    """The person agrees. Their own session, signed in less than ten minutes ago: the gesture an acceptance
    asks (ADR 0247 §2). It replaces the one in force for the same place."""
    require_person_session(principal, GIVING)
    require_fresh_authentication(principal, FRESH_MINUTES, gesture=GIVING)
    own = await maintained(session, organisation, principal.user_id)
    project = next((row for row in own if row.slug == project_slug), None)
    if project_slug is not None and project is None:
        raise unprocessable(
            f"`{project_slug}` is not a project you are a maintainer of (a project owner, an approver or an "
            "administrator of the organisation)"
        )
    if not own:
        raise unprocessable("you are a maintainer of no project of this organisation")
    now = utcnow()
    former = (
        await session.execute(
            select(StandingAcceptance)
            .where(
                StandingAcceptance.org_id == organisation.id,
                StandingAcceptance.user_id == principal.user_id,
                StandingAcceptance.revoked_at.is_(None),
                StandingAcceptance.project_id == project.id
                if project is not None
                else StandingAcceptance.project_id.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if former is not None:
        former.revoked_at = now
        await session.flush()
    row = StandingAcceptance(
        org_id=organisation.id,
        user_id=principal.user_id,
        project_id=project.id if project is not None else None,
        openers=openers,
        max_open=max_open,
        via=str(principal.credential),
        given_at=now,
        expires_at=now + timedelta(days=days),
    )
    session.add(row)
    await session.flush()
    await _audit(session, principal, "given", row)
    return Agreed(row, project, None)


async def revoke(
    session: AsyncSession, principal: Principal, organisation: Organization, agreement_id: str
) -> None:
    """The person ends it: from their own session, with no fresher sign-in, since it lends nothing more. What
    it accepted stays accepted, and each is released as any other."""
    require_person_session(principal, ENDING)
    row = (
        await session.execute(
            select(StandingAcceptance)
            .where(
                StandingAcceptance.id == agreement_id,
                StandingAcceptance.org_id == organisation.id,
                StandingAcceptance.user_id == principal.user_id,
                StandingAcceptance.revoked_at.is_(None),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("Agreement", agreement_id)
    row.revoked_at = utcnow()
    await _audit(session, principal, "revoked", row)


async def _audit(session: AsyncSession, principal: Principal, gesture: str, row: StandingAcceptance) -> None:
    await record(
        session,
        principal,
        f"responsibility.standing_acceptance.{gesture}",
        org_id=row.org_id,
        target_type="standing_acceptance",
        target_id=row.id,
        project_id=row.project_id,
        openers=row.openers,
        max_open=row.max_open,
        expires_at=aware(row.expires_at).isoformat(),
        via=principal.credential,
    )


async def given_at(session: AsyncSession, items: Sequence[WorkItem]) -> dict[str, datetime]:
    """When each agreement a page's work items were accepted through was given, in one query."""
    ids = {item.responsible_agreement_id for item in items if item.responsible_agreement_id}
    if not ids:
        return {}
    rows = await session.execute(
        select(StandingAcceptance.id, StandingAcceptance.given_at).where(StandingAcceptance.id.in_(ids))
    )
    return {str(key): aware(at) for key, at in rows.tuples()}
