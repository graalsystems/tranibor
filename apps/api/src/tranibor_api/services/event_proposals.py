# SPDX-License-Identifier: Apache-2.0
"""An event proposal waits in the person's pending list and only their own session confirms it (S89-67,
ADR 0273 §11).

A `propose` rule of a person (`event_rules`) files a proposal here when an event addressed to them matches: to
start a project's workflow, with the fields the rule's JSON pointers took from the event and the event's own
link, seven days on. Nothing starts. The proposal is owner-only (`/me/pending` lists it, a restrictive policy
keeps it from everybody else).

Filing checks what the rule names: the project is a shared project of the organisation, the workflow is
published there, and the person may control items there; a rule whose target is not that files nothing and
the journal says why. The person's count of open proposals is bounded.

Confirming (`confirm`) is the person's own gesture: a person session (a token is 403), authenticated less than
ten minutes ago, whatever the organisation's `approval_freshness_s` says, because the decision is reached from
a chat. It re-checks `item:control` in the project with the person's rights AT THAT MOMENT (403, nothing
created), then files the work item through the one creation path (`tickets.create_work_item`), the person as
principal, so its initiator is `person:<email>` and the workflow's inputs validate the fields (422, nothing
created, the proposal still waits). An expired proposal is a 409. Refusing keeps a reason. Both are audited.

The event's text is never kept unless a rule's pointer takes it into a field, and the author never is: a
pointer into `/actor` or `/addressed` is a 422 when the rule is written.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ChatEvent, Role
from tranibor_core import utcnow

from ..audit import record
from ..db.models import EventProposal, EventRule, Membership, Organization, Project, User, WorkItem
from ..errors import ApiError, conflict, not_found, unprocessable
from ..freshness import require_fresh_authentication
from ..rbac import Permission, Principal
from ..schemas import WorkItemCreate
from ..schemas.event_proposals import EventProposalDto
from . import confidential
from .definitions import active_workflow_named
from .responsibility import confirming
from .spaces import capabilities, held_by
from .tickets import create_work_item

#: How long a proposal waits, and how many a person may have waiting at once.
LIFETIME: Final = timedelta(days=7)
MAX_OPEN: Final = 100
#: A confirmation from a chat is a decision: the session must be this fresh.
FRESH_MINUTES: Final = 10
#: What a field takes from the event: a pointer into these members, scalars only, cut at this length.
POINTABLE: Final = frozenset({"text", "permalink", "kind", "source", "connector", "where", "ts"})
POINTER: Final = re.compile(r"^(/[A-Za-z_][A-Za-z0-9_]*){1,3}$")
MAX_FIELDS: Final = 20
FIELD_MAX: Final = 2000


def check_fields(fields: object) -> None:
    """422 for a rule's `fields` that could take anything but a scalar of the event's own content."""
    if fields is None:
        return
    if not isinstance(fields, dict) or len(fields) > MAX_FIELDS:
        raise unprocessable(f"`fields` maps at most {MAX_FIELDS} field names to JSON pointers into the event")
    for name, pointer in fields.items():
        if not isinstance(name, str) or not 0 < len(name) <= 64:
            raise unprocessable("a field's name is 1 to 64 characters")
        if not isinstance(pointer, str) or not POINTER.match(pointer):
            raise unprocessable(f"the field `{name}` needs a JSON pointer such as `/text`")
        if pointer.split("/")[1] not in POINTABLE:
            raise unprocessable(
                f"the field `{name}` points at `{pointer}`: an event's people are never copied into a "
                f"proposal, only {', '.join(sorted(POINTABLE))}"
            )


def take(event: ChatEvent, pointers: dict[str, str]) -> dict[str, Any]:
    """What the rule's pointers take from the event; a pointer to no scalar takes nothing."""
    document = event.model_dump(mode="json")
    taken: dict[str, Any] = {}
    for name, pointer in pointers.items():
        node: Any = document
        for part in pointer.split("/")[1:]:
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, str):
            taken[name] = node[:FIELD_MAX]
        elif isinstance(node, (int, float, bool)):
            taken[name] = node
    return taken


async def _principal(session: AsyncSession, org: Organization, user: User) -> Principal:
    """The person with their roles in the organisation and its projects, as their own request carries them."""
    rows = await session.execute(
        select(Membership.role, Project.slug)
        .outerjoin(Project, Project.id == Membership.project_id)
        .where(Membership.user_id == user.id, Membership.org_id == org.id)
    )
    org_roles: dict[str, Role] = {}
    project_roles: dict[str, Role] = {}
    for role, slug in rows.all():
        if slug:
            project_roles[f"{org.slug}/{slug}"] = Role(role)
        else:
            org_roles[org.slug] = Role(role)
    return Principal(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name or "",
        org_roles=org_roles,
        project_roles=project_roles,
        spaces=await held_by(session, user, {org.id: org.slug}) if org_roles or project_roles else {},
        confidential=await confidential.marked(session, {org.id: org.slug}),
        groups=[str(g) for g in (user.groups or [])],
    )


async def file_proposal(
    session: AsyncSession,
    rule: EventRule,
    event: ChatEvent,
    org: Organization,
    user: User,
    *,
    now: datetime | None = None,
) -> str | None:
    """Writes the proposal a `propose` rule makes of this event; the code of why it could not, or `None`.
    A replay of the same event for the same rule files nothing twice."""
    now = now or utcnow()
    target = rule.target or {}
    project = (
        await session.execute(
            select(Project).where(Project.org_id == org.id, Project.slug == target.get("project"))
        )
    ).scalar_one_or_none()
    if project is None or not capabilities(project).launches:
        return "project_unknown"
    workflow = str(target.get("workflow"))
    if await active_workflow_named(session, project.id, workflow) is None:
        return "workflow_unknown"
    if not (await _principal(session, org, user)).can(Permission.ITEM_CONTROL, org.slug, project.slug):
        return "no_project_right"
    held = (
        await session.execute(
            select(EventProposal.id).where(
                EventProposal.user_id == user.id,
                EventProposal.rule_id == rule.id,
                EventProposal.connector == event.connector,
                EventProposal.event_id == event.event_id,
            )
        )
    ).first()
    if held is not None:
        return None
    if await _open_count(session, org.id, user.id, now) >= MAX_OPEN:
        return "too_many_proposals"
    session.add(
        EventProposal(
            org_id=org.id,
            user_id=user.id,
            project_id=project.id,
            rule_id=rule.id,
            connector=event.connector,
            event_id=event.event_id,
            source=event.source,
            workflow=workflow,
            title=f"{rule.name} ({event.source})"[:500],
            fields=take(event, dict(target.get("fields") or {})),
            permalink=(event.permalink or None) and event.permalink[:2048],
            expires_at=now + LIFETIME,
        )
    )
    await session.flush()
    return None


async def _open_count(session: AsyncSession, org_id: str, user_id: str, now: datetime) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(EventProposal)
                .where(
                    EventProposal.org_id == org_id,
                    EventProposal.user_id == user_id,
                    EventProposal.status == "proposed",
                    EventProposal.expires_at > now,
                )
            )
        ).scalar_one()
    )


def _aware(value: datetime) -> datetime:
    from tranibor_core.domain import aware

    return aware(value) or value


def _status(row: EventProposal, now: datetime) -> str:
    return "expired" if row.status == "proposed" and _aware(row.expires_at) <= now else row.status


async def _dto(session: AsyncSession, row: EventProposal, now: datetime) -> EventProposalDto:
    project = await session.get(Project, row.project_id)
    org = await session.get(Organization, row.org_id)
    item = await session.get(WorkItem, row.work_item_id) if row.work_item_id else None
    return EventProposalDto(
        id=row.id,
        org=org.slug if org else "",
        project_slug=project.slug if project else "",
        workflow=row.workflow,
        title=row.title,
        fields=dict(row.fields or {}),
        permalink=row.permalink,
        source=row.source,
        status=_status(row, now),
        reason=row.reason,
        work_item_id=row.work_item_id,
        work_item_key=item.tracker_key if item else None,
        created_at=row.created_at,
        expires_at=row.expires_at,
        decided_at=row.decided_at,
    )


async def _own(
    session: AsyncSession, principal: Principal, proposal_id: str, *, lock: bool = False
) -> EventProposal:
    """The caller's own proposal; another person's is a 404, as an unknown one is. `lock` takes the row for
    update: a decision reads the status and then acts, so two at once must queue, the second to see the
    first's outcome (a 409), not to repeat it."""
    query = select(EventProposal).where(
        EventProposal.id == proposal_id, EventProposal.user_id == principal.user_id
    )
    row = (await session.execute(query.with_for_update() if lock else query)).scalar_one_or_none()
    if row is None:
        raise not_found("Event proposal", proposal_id)
    return row


async def read(session: AsyncSession, principal: Principal, proposal_id: str) -> EventProposalDto:
    return await _dto(session, await _own(session, principal, proposal_id), utcnow())


def _waiting(row: EventProposal, now: datetime) -> bool:
    return row.status == "proposed" and _aware(row.expires_at) > now


async def confirm(session: AsyncSession, principal: Principal, proposal_id: str) -> EventProposalDto:
    """Files the work item as `principal`: the person's session, freshly signed in, and their rights now."""
    require_fresh_authentication(
        principal, FRESH_MINUTES, gesture="confirming a proposal made from a chat event"
    )
    now = utcnow()
    row = await _own(session, principal, proposal_id, lock=True)
    if row.status != "proposed":
        raise conflict(f"the proposal was already {row.status}", extra={"code": "proposal_decided"})
    if not _waiting(row, now):
        raise conflict(
            "the proposal expired: nothing is started, the event's rule proposes again on a new event",
            extra={"code": "proposal_expired"},
        )
    project = await session.get(Project, row.project_id)
    org = await session.get(Organization, row.org_id)
    if project is None or org is None:
        raise not_found("Project", row.project_id)
    if not principal.can(Permission.ITEM_CONTROL, org.slug, project.slug):
        raise ApiError(
            403,
            "Forbidden",
            f"you may not create work items in `{project.slug}` (it needs the contributor role there, or "
            "above): nothing is started",
            extra={"code": "proposal_forbidden"},
        )
    if await active_workflow_named(session, project.id, row.workflow) is None:
        raise conflict(
            f"the workflow `{row.workflow}` is no longer published in `{project.slug}`: nothing is started",
            extra={"code": "workflow_gone"},
        )
    item = await create_work_item(
        session,
        principal,
        project,
        WorkItemCreate(
            title=row.title,
            body=f"Proposed by the event rule {row.rule_id}, confirmed by {principal.email}.",
            workflow=row.workflow,
            fields=dict(row.fields or {}),
        ),
        birth=confirming(principal, "event", project),
    )
    row.status, row.decided_at, row.work_item_id = "confirmed", now, item.id
    await record(
        session, principal, "event_proposal.confirm", org_id=org.id, target_type="event_proposal",
        target_id=row.id, project=project.slug, workflow=row.workflow, work_item=item.id,
    )  # fmt: skip
    await session.flush()
    return await _dto(session, row, now)


async def refuse(
    session: AsyncSession, principal: Principal, proposal_id: str, reason: str
) -> EventProposalDto:
    """The person says no, and why. A proposal already decided or past its seven days is a 409."""
    now = utcnow()
    row = await _own(session, principal, proposal_id, lock=True)
    if row.status != "proposed":
        raise conflict(f"the proposal was already {row.status}", extra={"code": "proposal_decided"})
    if not _waiting(row, now):
        raise conflict("the proposal expired", extra={"code": "proposal_expired"})
    row.status, row.decided_at, row.reason = "refused", now, reason.strip()[:500]
    await record(
        session, principal, "event_proposal.refuse", org_id=row.org_id, target_type="event_proposal",
        target_id=row.id, reason=row.reason,
    )  # fmt: skip
    await session.flush()
    return await _dto(session, row, now)


async def waiting(
    session: AsyncSession,
    principal: Principal,
    *,
    org: str | None,
    project_slug: str | None,
    limit: int,
    now: datetime | None = None,
) -> list[tuple[EventProposal, str, str]]:
    """The caller's open proposals, oldest first, with their organisation's and project's slugs, that the
    caller could confirm now (their right to control items in the project is read here, as `confirm` does)."""
    now = now or utcnow()
    orgs = sorted(o for o in principal.org_roles if org is None or o == org) or sorted(
        {
            key.split("/", 1)[0]
            for key in principal.project_roles
            if org is None or key.split("/", 1)[0] == org
        }
    )
    if not orgs:
        return []
    where = [
        EventProposal.user_id == principal.user_id,
        EventProposal.status == "proposed",
        EventProposal.expires_at > now,
        Organization.slug.in_(orgs),
    ]
    if project_slug is not None:
        where.append(Project.slug == project_slug)
    rows = (
        await session.execute(
            select(EventProposal, Organization.slug, Project.slug)
            .join(Organization, EventProposal.org_id == Organization.id)
            .join(Project, EventProposal.project_id == Project.id)
            .where(*where)
            .order_by(EventProposal.created_at, EventProposal.id)
            .limit(limit)
        )
    ).all()
    return [(p, o, s) for p, o, s in rows if principal.can(Permission.ITEM_CONTROL, o, s)]


__all__ = [
    "FRESH_MINUTES",
    "LIFETIME",
    "MAX_OPEN",
    "check_fields",
    "confirm",
    "file_proposal",
    "read",
    "refuse",
    "take",
    "waiting",
]
