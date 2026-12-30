# SPDX-License-Identifier: Apache-2.0
"""What waits for the person, across the organisations they belong to (ADR 0154 §4, G8).

Five kinds, each read from its own table and each filtered by the rule of the route that decides it, so
that the list never offers what the decision would refuse:

- `human_step`: a waiting human request the person may answer themselves (`own_requests`: read right,
  `item:decide`, the request addressed to them or their groups, never an administrator's override).
- `governed_action`: an action `pending_approval` of a project they read, that they may approve: the rule's
  rank, its group, its separation of duties (`_one_of_its_approvers`, the very check `decide` applies), and
  not one they have already decided, nor one whose work item or project is over (`ended_actions`).
- `conversation_action` and `launch`: the writes and the workflow starts an assistant proposed in THEIR
  conversations (`ConversationAction.kind`), `proposed`, not decided and not expired.

The list is a read: it decides nothing, and a decision still needs the person's session (ADR 0154 §7).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db.models import Action, ConversationAction, Organization, Project, WorkItem
from ..errors import ApiError
from ..knowledge.marked import readable_ids
from ..rbac import Permission, Principal
from ..schemas.pending import PendingDecision, PendingItem, PendingWhere
from ..tenant_host import org_base_url
from . import actions as governed
from . import event_proposals
from .action_preview import summary_phrase_of
from .approver_facts import approver_facts
from .conversation_actions import awaits_the_person, confirm_url
from .decision_drafts import own_requests
from .ended_actions import ended_ids
from .spaces import listed

#: How many of each kind are read before the merge. The organisation and the project are applied IN the
#: queries, before this cut, so another organisation's backlog never takes this one's place; a kind that
#: reaches the cut says so (`PendingReading.capped`) and its count is then a lower bound, never a total.
#: Every kind is read OLDEST first, so a cut drops the newest and the oldest wait of a group stays true.
READ_AHEAD = 500


@dataclass(frozen=True, slots=True)
class PendingReading:
    """What waits, newest first, and whether a kind was cut at `READ_AHEAD` (so `len(items)` is a floor)."""

    items: list[PendingItem]
    capped: bool


async def _console(org: str | None, path: str) -> str:
    """A console link for something of organisation `org`: its verified host when it has one (ADR 0175)."""
    return f"{await org_base_url(org, get_settings())}{path}"


def _utc(value: datetime) -> datetime:
    from tranibor_core.domain import aware

    return aware(value) or value


async def _human_steps(
    session: AsyncSession, principal: Principal, org: str | None, project_slug: str | None
) -> tuple[list[PendingItem], bool]:
    found: list[PendingItem] = []
    owned = await own_requests(
        session, principal, org_slug=org, project_slug=project_slug, limit=READ_AHEAD + 1
    )
    capped = len(owned) > READ_AHEAD
    for own in owned[:READ_AHEAD]:
        payload = own.request.payload or {}
        what = payload.get("question") or payload.get("summary") or own.item.title
        found.append(
            PendingItem(
                kind="human_step",
                id=own.request.id,
                what=str(what),
                where=PendingWhere(
                    org=own.org,
                    project_slug=own.project.slug,
                    work_item_id=own.item.id,
                    work_item_key=own.item.tracker_key,
                ),
                since=_utc(own.request.requested_at),
                due_at=_utc(own.request.due_at) if own.request.due_at else None,
                decision=PendingDecision(
                    path=f"/work-items/{own.item.id}/decisions",
                    url=await _console(own.org, f"/p/{own.project.slug}/items/{own.item.id}#decision"),
                ),
            )
        )
    return found, capped


async def governed_actions(
    session: AsyncSession, principal: Principal, only_org: str | None, project_slug: str | None
) -> tuple[list[PendingItem], bool]:
    """The governed actions this person may approve now, and whether more were left unread."""
    orgs = sorted(set(principal.org_roles) | {key.split("/", 1)[0] for key in principal.project_roles})
    if only_org is not None:
        orgs = [o for o in orgs if o == only_org]
    if not orgs:
        return [], False
    where = [Action.status == "pending_approval", Organization.slug.in_(orgs), listed()]
    if project_slug is not None:
        where.append(Project.slug == project_slug)
    read = (
        await session.execute(
            select(Action, Project, Organization.slug)
            .join(Project, Action.project_id == Project.id)
            .join(Organization, Project.org_id == Organization.id)
            .where(*where)
            .order_by(Action.created_at, Action.id)  # oldest first, see READ_AHEAD
            .limit(READ_AHEAD + 1)
        )
    ).all()
    capped = len(read) > READ_AHEAD
    read = read[:READ_AHEAD]
    found: list[PendingItem] = []
    me = principal.email.lower()
    rows = [(a, p, o) for a, p, o in read if principal.can(Permission.PROJECT_READ, o, p.slug)]
    over = await ended_ids(session, [a for a, _, _ in rows])  # its work item or its project is over (S100-17)
    rows = [row for row in rows if row[0].id not in over]
    # Their work items in one query, and whether the caller reads each, once per organisation (#2285).
    wanted = sorted({action.work_item_id for action, _, _ in rows if action.work_item_id})
    items: dict[str, WorkItem] = {}
    if wanted:
        items = {
            i.id: i
            for i in (await session.execute(select(WorkItem).where(WorkItem.id.in_(wanted)))).scalars()
        }
    seen: set[str] = set()
    for org_id in sorted({project.org_id for _, project, _ in rows}):
        of_org = [items[a.work_item_id] for a, p, _ in rows if p.org_id == org_id and a.work_item_id in items]
        seen |= await readable_ids(session, principal, of_org, org_id)
    facts = await approver_facts(session, principal, [(action, project) for action, project, _ in rows])
    for action, project, org in rows:
        item = items.get(action.work_item_id) if action.work_item_id else None
        if item is not None and item.id not in seen:
            continue  # the action is the run's content (ADR 0114)
        if any(str(d.get("by", "")).lower() == me for d in action.decisions or []):
            continue  # already decided: the decision route says so
        try:
            await governed._one_of_its_approvers(
                session, project, org, action, principal, "deciding", "decide", facts
            )
        except ApiError:
            continue  # rank, group or separation of duties: not theirs to decide
        found.append(
            PendingItem(
                kind="governed_action",
                id=action.id,
                what=action.title,
                where=PendingWhere(
                    org=org,
                    project_slug=project.slug,
                    work_item_id=item.id if item else None,
                    work_item_key=item.tracker_key if item else None,
                ),
                since=_utc(action.created_at),
                decision=PendingDecision(
                    path=f"/projects/{project.id}/actions/{action.id}/decision",
                    url=await _console(org, f"/p/{project.slug}/actions/{action.id}"),
                ),
            )
        )
    return found, capped


async def _conversation_actions(
    session: AsyncSession, principal: Principal, org: str | None, project_slug: str | None
) -> tuple[list[PendingItem], bool]:
    orgs = sorted(o for o in principal.org_roles if org is None or o == org)
    where = [
        ConversationAction.user_id == principal.user_id,
        awaits_the_person(),
        Organization.slug.in_(orgs),
    ]
    if project_slug is not None:
        where.append(ConversationAction.kind == "launch")  # only a start names a project
    rows = (
        await session.execute(
            select(ConversationAction, Organization.slug)
            .join(Organization, ConversationAction.org_id == Organization.id)
            .where(*where)
            .order_by(ConversationAction.created_at, ConversationAction.id)  # oldest first, as above
            .limit(READ_AHEAD + 1)
        )
    ).all()
    capped = len(rows) > READ_AHEAD
    found: list[PendingItem] = []
    for action, org_slug in rows[:READ_AHEAD]:
        org_of = org_slug
        target: dict[str, Any] = action.target or {}
        launch = action.kind == "launch"
        if project_slug is not None and target.get("project") != project_slug:
            continue
        found.append(
            PendingItem(
                kind="launch" if launch else "conversation_action",
                id=action.id,
                what=action.summary,
                what_phrase=summary_phrase_of(action),
                where=PendingWhere(
                    org=org_of,
                    project_slug=target.get("project") if launch else None,
                    conversation_id=action.conversation_id,
                ),
                since=_utc(action.created_at),
                decision=PendingDecision(
                    path=f"/me/conversations/{action.conversation_id}/actions/{action.id}/confirm",
                    url=confirm_url(action.conversation_id, action.id, await org_base_url(org_of)),
                ),
            )
        )
    return found, capped


async def _event_proposals(
    session: AsyncSession, principal: Principal, org: str | None, project_slug: str | None
) -> tuple[list[PendingItem], bool]:
    """What the person's own `propose` rules filed from chat events and they could confirm now (S89-67)."""
    rows = await event_proposals.waiting(
        session, principal, org=org, project_slug=project_slug, limit=READ_AHEAD + 1
    )
    found: list[PendingItem] = []
    for proposal, org_slug, slug in rows[:READ_AHEAD]:
        found.append(
            PendingItem(
                kind="event_proposal",
                id=proposal.id,
                what=f"{proposal.title}: start `{proposal.workflow}` in `{slug}`",
                where=PendingWhere(org=org_slug, project_slug=slug),
                since=_utc(proposal.created_at),
                due_at=_utc(proposal.expires_at),
                decision=PendingDecision(
                    path=f"/me/event-proposals/{proposal.id}/confirm",
                    url=await _console(org_slug, f"/space?proposal={proposal.id}"),
                ),
            )
        )
    return found, len(rows) > READ_AHEAD


async def read_pending(
    session: AsyncSession,
    principal: Principal,
    *,
    org: str | None = None,
    project_slug: str | None = None,
) -> PendingReading:
    """Everything that waits for the person, newest first, in `org` and `project_slug` when given. The
    scope is part of each kind's query: it filters before the cut, and `capped` says a kind was cut."""
    steps, steps_capped = await _human_steps(session, principal, org, project_slug)
    actions, actions_capped = await governed_actions(session, principal, org, project_slug)
    proposals, proposals_capped = await _conversation_actions(session, principal, org, project_slug)
    events, events_capped = await _event_proposals(session, principal, org, project_slug)
    items = [*steps, *actions, *proposals, *events]
    items.sort(key=lambda i: (i.since, i.id), reverse=True)
    return PendingReading(items, steps_capped or actions_capped or proposals_capped or events_capped)


async def pending_for(session: AsyncSession, principal: Principal, *, limit: int = 100) -> list[PendingItem]:
    """Everything that waits for the person, newest first, cut at `limit`."""
    return (await read_pending(session, principal)).items[:limit]
