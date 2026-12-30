# SPDX-License-Identifier: Apache-2.0
"""Who answers a waiting human request (ADR 0153): a person, a group, or a person first.

A workflow's human actor names a `group`, a `user` (an e-mail), or both. The rules, checked where a
person answers, on top of the rank (`ITEM_DECIDE`):

- **a person alone**: only that person answers;
- **a group alone**: a member of the group answers (ADR 0044, unchanged);
- **both**: the person is asked first; once the request's SLA has passed (its `due_at`), a member of
  the group may answer too, and the person still may;
- **an organisation administrator may always answer**, audited as `workitem.decision.group_override`
  with what it bypassed, so that a step addressed to someone who left never waits forever;
- **a personal installation's one person** (ADR 0242 §3) answers a step addressed to a group as its
  member (`step_verdict`): the step is theirs, listed by `GET /me/pending`, answered with a fresh
  authentication and recorded `sole_member: true`.

An organisation administrator may also **reassign** a waiting request: the new assignee is kept on
the request row (`human_requests.assignee`) and replaces the workflow's actor for that request only.
The workflow is not changed, and its digest does not move.

A human actor's `user` may be `{{ work_item.responsible }}` (ADR 0247 §9). It is resolved where the
request is listed or answered, never stored when the request is created: the work item's **accepted**
responsible person answers, so after a hand-over the new holder answers once they accept, and the previous
one no longer does. An offered person answers nothing. With a `group` the group answers at once while
nobody has accepted (there is no person to wait for), and after the SLA otherwise; without one only an
administrator's override or a reassignment moves the request. A reassigned request keeps its override.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import RESPONSIBLE_TEMPLATE, HumanActor, Role, Workflow
from tranibor_core import utcnow
from tranibor_core.dsl.groups import group_for

from ..db.models import HumanRequest, Membership, Project, User, WorkItem
from ..personal_installation import decides_alone
from ..rbac import Principal
from .approver_facts import SoleMember
from .definitions import work_item_workflows, workflow_model
from .human_groups import groups_for_org
from .human_requests import DEFAULT_SLA_HOURS

Verdict = Literal["ok", "override", "refused"]


@dataclass(frozen=True)
class StepAssignee:
    """Who a request is addressed to. `user` is lowercase; `group` is resolved for the project."""

    user: str | None
    group: str | None
    #: True when an organisation administrator reassigned the request (the row's override).
    reassigned: bool = False
    #: The step is addressed to the work item's responsible person (ADR 0247 §9): `user` is their address
    #: when they have accepted the item, `None` while nobody has.
    responsible: bool = False

    def as_dict(self) -> dict[str, Any]:
        # `responsible` only when true: an audit entry of a reassignment keeps the shape it always had.
        return {
            "user": self.user,
            "group": self.group,
            "reassigned": self.reassigned,
            **({"responsible": True} if self.responsible else {}),
        }


def names_the_responsible(actor: HumanActor) -> bool:
    """Whether the actor's `user` is the template, `{{ work_item.responsible }}`."""
    return bool(actor.user) and actor.user.strip() == RESPONSIBLE_TEMPLATE  # type: ignore[union-attr]


def assignee_from_actor(
    actor: HumanActor | None, project_slug: str | None, *, holder: str | None = None
) -> StepAssignee | None:
    """What a workflow's human actor names, or `None` when it names nobody (an empty group).

    `holder` is the e-mail address of the work item's ACCEPTED responsible person, or `None` when nobody
    has accepted it: only the template reads it. A step addressed to the template is never `None`, since
    a step that names nobody would be answered by anyone."""
    if actor is None:
        return None
    group = group_for(actor.group, project_slug) if actor.group and actor.group.strip() else None
    if names_the_responsible(actor):
        return StepAssignee(user=holder.strip().lower() if holder else None, group=group, responsible=True)
    user = actor.user.strip().lower() if actor.user else None
    if user is None and group is None:
        return None
    return StepAssignee(user=user, group=group)


async def accepted_holders(session: AsyncSession, items: Sequence[WorkItem]) -> dict[str, str]:
    """The e-mail address, lowercase, of each work item's accepted responsible person, in one query for
    all of them; an item nobody accepted, or whose holder the session does not read, is left out."""
    held = {
        item.id: item.responsible_user_id
        for item in items
        if item.responsible_user_id and item.responsible_state == "accepted"
    }
    if not held:
        return {}
    read = await session.execute(select(User.id, User.email).where(User.id.in_(set(held.values()))))
    emails = {str(user_id): str(email).strip().lower() for user_id, email in read.all() if email}
    return {item_id: emails[user_id] for item_id, user_id in held.items() if user_id in emails}


def assignee_of_row(row: HumanRequest) -> StepAssignee | None:
    """The override an administrator recorded on the request, or `None`."""
    override = row.assignee or None
    if not override:
        return None
    user = override.get("user")
    group = override.get("group")
    return StepAssignee(
        user=str(user).lower() if user else None, group=str(group) if group else None, reassigned=True
    )


def actor_of_the_step(workflow: Workflow, transition_id: str | None) -> HumanActor | None:
    """The human actor of the transition a request belongs to, or `None`."""
    if not transition_id:
        return None
    for transition in workflow.transitions:
        if transition.key == transition_id:
            actor = workflow.actor_of(transition)
            return actor if isinstance(actor, HumanActor) else None
    return None


async def assignee_of_the_request(
    session: AsyncSession, item: WorkItem, row: HumanRequest
) -> StepAssignee | None:
    """Who the request is addressed to now: the administrator's override, else the workflow's actor
    (read from the workflow the work item was born in, at the request's transition)."""
    (assignee,) = await assignees_of_requests(session, [(item, row)])
    return assignee


async def assignees_of_requests(
    session: AsyncSession, requests: Sequence[tuple[WorkItem, HumanRequest]]
) -> list[StepAssignee | None]:
    """`assignee_of_the_request` of each (work item, request), in order: the workflows of the whole list
    read at once, each parsed once, and the projects' slugs in one query, never once per request (the
    inbox, `/me/pending`)."""
    needing = [item for item, row in requests if assignee_of_row(row) is None]
    if not needing:
        return [assignee_of_row(row) for _, row in requests]
    workflows = await work_item_workflows(session, needing)
    project_ids = sorted({item.project_id for item in needing})
    read = await session.execute(select(Project.id, Project.slug).where(Project.id.in_(project_ids)))
    slugs = {str(project_id): str(slug) for project_id, slug in read.all()}
    models: dict[str | None, Workflow] = {}
    holders = await accepted_holders(session, needing)
    found: list[StepAssignee | None] = []
    for item, row in requests:
        override = assignee_of_row(row)
        if override is not None:
            found.append(override)
            continue
        workflow = workflows.get(item.id)
        key = workflow.id if workflow is not None else None
        if key not in models:
            models[key] = workflow_model(workflow)
        actor = actor_of_the_step(models[key], row.transition_id)
        found.append(
            None
            if actor is None
            else assignee_from_actor(actor, slugs.get(item.project_id), holder=holders.get(item.id))
        )
    return found


def sla_passed(row: HumanRequest, now: datetime | None = None) -> bool:
    """Whether the request's SLA has passed: its `due_at`, else 24 h after it was asked."""
    due = row.due_at or (row.requested_at + timedelta(hours=DEFAULT_SLA_HOURS))
    if due.tzinfo is None:  # SQLite hands back a naive UTC datetime
        due = due.replace(tzinfo=UTC)
    return (now or utcnow()) >= due


def decider_verdict(
    principal: Principal,
    org_slug: str,
    assignee: StepAssignee | None,
    *,
    after_sla: bool,
    sole_member: bool = False,
) -> Verdict:
    """`ok`, `override` (an organisation administrator the step is not addressed to) or `refused`.

    `sole_member`: the person is a personal installation's one person (ADR 0242 §3), who meets a group's
    condition alone wherever the group may answer; the caller has established it (`step_verdict`)."""
    if assignee is None:
        return "ok"
    if assignee.user and (principal.email or "").strip().lower() == assignee.user:
        return "ok"
    group_may_answer = assignee.group is not None and (assignee.user is None or after_sla)
    if group_may_answer and (sole_member or assignee.group in groups_for_org(principal.groups, org_slug)):
        return "ok"
    if principal.org_roles.get(org_slug) == Role.ORG_ADMIN:
        return "override"
    return "refused"


async def step_verdict(
    session: AsyncSession,
    principal: Principal,
    org_slug: str,
    org_id: str,
    assignee: StepAssignee | None,
    *,
    after_sla: bool,
    alone: SoleMember | None = None,
) -> tuple[Verdict, list[str]]:
    """`decider_verdict`, and what the step asked of other people that a personal installation's one person
    met alone (ADR 0242 §3): `["group:<name>"]` when the step is addressed to a group they are outside of,
    which no identity provider gives them; empty otherwise. When it is not empty the verdict is `ok`, and
    the caller records it (`personal_installation.decided_alone`). The fresh authentication does not hang on
    it: the caller asks it of the sole member for every step they answer (ADR 0242 §3). `alone`: a list's
    reading of who decides alone, once per organisation rather than once per step."""
    verdict = decider_verdict(principal, org_slug, assignee, after_sla=after_sla)
    if verdict == "ok" or assignee is None:
        return verdict, []
    if decider_verdict(principal, org_slug, assignee, after_sla=after_sla, sole_member=True) != "ok":
        return verdict, []
    if not await (alone.decides(org_id) if alone else decides_alone(session, org_id, principal)):
        return verdict, []
    return "ok", [f"group:{assignee.group}"]


def refusal(assignee: StepAssignee, *, after_sla: bool) -> str:
    """Why a person may not answer, in words that say who may."""
    groups = "(the organisation's groups, or the identity provider's as of your last sign-in)"
    if assignee.user and assignee.group and not after_sla:
        return (
            f"this step is addressed to `{assignee.user}` first: the group `{assignee.group}` may "
            "answer it once its SLA has passed"
        )
    if assignee.responsible and not assignee.user:
        return (
            "this step is addressed to the work item's responsible person, and nobody has accepted the "
            "work item yet: it waits for them to accept it"
            + (f" (the group `{assignee.group}` may answer meanwhile)" if assignee.group else "")
        )
    if assignee.user and assignee.group:
        return (
            f"this step is addressed to `{assignee.user}` and, its SLA passed, to the group "
            f"`{assignee.group}`: only they answer it {groups}"
        )
    if assignee.user:
        return f"this step is addressed to `{assignee.user}`: only that person answers it"
    return f"this step is addressed to the group `{assignee.group}`: only its members answer it {groups}"


async def users_known_in(session: AsyncSession, org_id: str) -> set[str]:
    """The e-mail addresses of the organisation's members, lowercase (any membership counts)."""
    rows = (
        await session.execute(
            select(func.lower(User.email))
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.org_id == org_id)
        )
    ).scalars()
    return {str(email) for email in rows if email}


def unknown_user_warnings(workflow: Any, known: set[str]) -> list[dict[str, Any]]:
    """A human actor whose `user` is not a member of the organisation: a step addressed to them waits
    until an organisation administrator answers or reassigns it."""
    issues = []
    for actor_id, actor in workflow.actors.items():
        if not isinstance(actor, HumanActor) or not actor.user:
            continue
        if actor.user.strip().lower() in known or names_the_responsible(actor):
            continue
        issues.append(
            {
                "code": "actor.user_unknown",
                "message": (
                    f"the person `{actor.user}` of actor `{actor_id}` is not a member of this "
                    "organisation: a step addressed to them waits until an organisation administrator "
                    "answers or reassigns it"
                ),
                "path": f"/actors/{actor_id}/user",
            }
        )
    return issues
