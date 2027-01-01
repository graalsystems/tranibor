# SPDX-License-Identifier: Apache-2.0
"""What the check of an action's approver reads, for a whole list of actions at once (S100-20, #3976).

`actions._one_of_its_approvers` weighs one action: who owns the agent that proposed it, whose runner ran it,
who is responsible for its work item. A decision reads them for its action. The list of what waits for a
person weighs hundreds, and reads them here in three statements whatever their number; the check is the
same, only where it looks changes. Nothing is locked: a list decides nothing."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import not_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import RESPONSIBLE_TEMPLATE
from tranibor_core.placement import outpost_of

from ..db.models import Action, Agent, Outpost, Project, Run, User, WorkItem
from ..personal_installation import decides_alone
from ..rbac import Principal
from .offered_by_default import ONLY_BY_DEFAULT


def agent_slug(proposed_by: dict[str, Any]) -> str | None:
    """The slug of the agent that proposed, or None when a person or the platform did."""
    if proposed_by.get("kind") != "agent":
        return None
    return str(proposed_by.get("id", "")).removeprefix("agent:")


def names_the_responsible(approval: dict[str, Any]) -> bool:
    """Whether the rule excludes whoever is responsible for the work item at the time of the decision."""
    template = RESPONSIBLE_TEMPLATE.lower()
    return any(str(entry).strip().lower() == template for entry in approval.get("excluded") or [])


@dataclass(slots=True)
class SoleMember:
    """`decides_alone`, read once per organisation for a list: the answer is the person's, not the item's."""

    session: AsyncSession
    principal: Principal
    read: dict[str, bool] = field(default_factory=dict)

    async def decides(self, org_id: str) -> bool:
        if org_id not in self.read:
            self.read[org_id] = await decides_alone(self.session, org_id, self.principal)
        return self.read[org_id]


@dataclass(frozen=True, slots=True)
class ApproverFacts:
    #: `(organisation id, agent slug)` -> the address of the agent's owner, lowercase
    agent_owners: dict[tuple[str, str], str]
    #: run id -> the id of the person whose own runner executed it
    runner_owners: dict[str, str]
    #: work item id -> the address of whoever holds it, lowercase
    responsibles: dict[str, str]
    alone: SoleMember


async def approver_facts(
    session: AsyncSession, principal: Principal, actions: Sequence[tuple[Action, Project]]
) -> ApproverFacts:
    agents = {(p.org_id, slug) for a, p in actions if (slug := agent_slug(a.proposed_by or {})) is not None}
    runs = {a.run_id for a, _ in actions if a.run_id is not None}
    held = {a.work_item_id for a, _ in actions if a.work_item_id and names_the_responsible(a.approval or {})}
    owners: dict[tuple[str, str], str] = {}
    if agents:
        owned = await session.execute(
            select(Agent.org_id, Agent.slug, User.email)
            .join(User, User.id == Agent.owner_id)
            .where(tuple_(Agent.org_id, Agent.slug).in_(sorted(agents)))
        )
        owners = {(str(org_id), slug): email.lower() for org_id, slug, email in owned.all()}
    runners: dict[str, str] = {}
    if runs:
        placed = await session.execute(select(Run.id, Run.executed_at).where(Run.id.in_(sorted(runs))))
        outposts = {run: outpost for run, at in placed.all() if (outpost := outpost_of(at)) is not None}
        if outposts:
            kept = await session.execute(
                select(Outpost.id, Outpost.owner_user_id).where(
                    Outpost.id.in_(sorted(set(outposts.values()))), Outpost.owner_user_id.is_not(None)
                )
            )
            people = {str(outpost): str(owner) for outpost, owner in kept.all()}
            runners = {run: people[outpost] for run, outpost in outposts.items() if outpost in people}
    responsibles: dict[str, str] = {}
    if held:
        named = await session.execute(
            select(WorkItem.id, User.email)
            .join(User, WorkItem.responsible_user_id == User.id)
            .where(WorkItem.id.in_(sorted(held)), not_(ONLY_BY_DEFAULT))
        )
        responsibles = {str(item): email.strip().lower() for item, email in named.all()}
    return ApproverFacts(owners, runners, responsibles, SoleMember(session, principal))
