# SPDX-License-Identifier: Apache-2.0
"""Every agent has a responsible person, kept true when people leave (ADR 0252, S90-13).

The responsible person is the agent's `owner_id`. They must be a member who can manage the agent
(`can_manage`): an `org_admin` for any agent, a `project_owner` of a project agent's project, and the
owner of a personal agent. When a member is removed from the organisation or from a project, each agent
they are responsible for and can no longer manage is handed over in the same transaction (`hand_over`):
a project agent to the project's oldest `project_owner`, else the organisation's oldest `org_admin`; an
organisation agent to the oldest `org_admin`; a personal agent loses its owner (its administrators are
then the organisation's, as `agent_governance` already reads a null owner). The order is deterministic, so
two replicas or a retry pick the same person.

The responsible person is told (ADR 0252 §1), in their inbox: when they become responsible
(`now_responsible`), when the agent is suspended (`suspended`: a budget, a stop), and when its eval gate
refuses a publication or a promotion (`eval_refused`, written in a transaction of its own: the request that
refused rolls back).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role

from ..audit import record
from ..db.models import Agent, Membership, Organization, User

#: The scopes whose agents have a responsible person; a platform agent is the deployment's.
SCOPES_WITH_A_RESPONSIBLE = ("org", "project", "personal")


async def _memberships(session: AsyncSession, org_id: str, user_id: str) -> list[Membership]:
    return list(
        (
            await session.execute(
                select(Membership).where(Membership.org_id == org_id, Membership.user_id == user_id)
            )
        ).scalars()
    )


def _manages(memberships: list[Membership], agent: Agent) -> bool:
    """Whether these memberships hold the right to manage the agent (ADR 0061 §2)."""
    if any(m.role == str(Role.ORG_ADMIN) and m.project_id is None for m in memberships):
        return True
    if agent.scope == "project":
        return any(
            m.role == str(Role.PROJECT_OWNER) and m.project_id == agent.project_id for m in memberships
        )
    if agent.scope == "personal":
        return bool(memberships)
    return False


async def can_manage(session: AsyncSession, org_id: str, agent: Agent, user_id: str) -> bool:
    """Whether `user_id` may be the agent's responsible person: a member able to manage it (ADR 0252 §2)."""
    return _manages(await _memberships(session, org_id, user_id), agent)


def who_may_be(agent: Agent) -> str:
    """The sentence a refusal names (ADR 0252 §2)."""
    if agent.scope == "project":
        return "a project_owner of its project or an org_admin"
    if agent.scope == "personal":
        return "a member of the organisation"
    return "an org_admin"


async def _oldest(
    session: AsyncSession, org_id: str, role: Role, project_id: str | None, but: str
) -> str | None:
    """The member holding `role` (at organisation scope, or in `project_id`) with the oldest membership."""
    scope = Membership.project_id == project_id if project_id else Membership.project_id.is_(None)
    row = (
        await session.execute(
            select(Membership.user_id)
            .where(
                Membership.org_id == org_id, Membership.role == str(role), Membership.user_id != but, scope
            )
            .order_by(Membership.created_at, Membership.id)
            .limit(1)
        )
    ).first()
    return str(row[0]) if row is not None else None


async def successor(session: AsyncSession, org_id: str, agent: Agent, leaving: str) -> str | None:
    """Who takes the agent over from `leaving` (ADR 0252 §3); None for a personal agent, orphaned instead."""
    if agent.scope == "personal":
        return None
    if agent.scope == "project":
        owner = await _oldest(session, org_id, Role.PROJECT_OWNER, agent.project_id, leaving)
        if owner is not None:
            return owner
    return await _oldest(session, org_id, Role.ORG_ADMIN, None, leaving)


async def hand_over(
    session: AsyncSession, principal: Any, organisation: Organization, user_id: str, reason: str
) -> list[dict[str, Any]]:
    """Hands over every agent `user_id` is responsible for and can no longer manage (ADR 0252 §3).

    Called in the transaction that removes the membership, after it is flushed. Each hand-over is audited
    `agent.transfer` with the reason and the previous responsible person; the new one watches the agent.
    Returns what was handed over, for the caller to say."""
    from .agent_social import auto_watch, notify

    agents = list(
        (
            await session.execute(
                select(Agent)
                .where(
                    Agent.org_id == organisation.id,
                    Agent.owner_id == user_id,
                    Agent.scope.in_(SCOPES_WITH_A_RESPONSIBLE),
                )
                .order_by(Agent.slug)
            )
        ).scalars()
    )
    memberships = await _memberships(session, organisation.id, user_id)
    leaving = await session.get(User, user_id)
    handed: list[dict[str, Any]] = []
    for agent in agents:
        if _manages(memberships, agent):
            continue
        new_owner = await successor(session, organisation.id, agent, user_id)
        agent.owner_id = new_owner
        await session.flush()
        if new_owner is None and agent.scope == "personal":
            # Read by nobody now: the promotion its owner asked for is withdrawn (ADR 0348 §13).
            from .agent_promotions import withdraw_for_orphaned

            await withdraw_for_orphaned(session, agent)
        if new_owner is not None:
            await auto_watch(session, agent, new_owner)
            await notify(session, agent, "now_responsible", principal, only=new_owner, reason=reason)
        after = (await session.get(User, new_owner)).email if new_owner else None  # type: ignore[union-attr]
        await record(
            session,
            principal,
            "agent.transfer",
            org_id=organisation.id,
            target_type="agent",
            target_id=agent.id,
            before=leaving.email if leaving else None,
            after=after,
            reason=reason,
            orphaned=new_owner is None,
        )
        handed.append({"agent": agent.slug, "to": after, "orphaned": new_owner is None})
    return handed


#: The release checks that are the agent's evals (ADR 0252 §1: "refused by its eval gate").
EVAL_CHECKS = frozenset({"eval_suite", "live_eval"})


async def tell_refused_by_evals(
    organisation: Organization,
    agent: Agent,
    actor: Any,
    *,
    version: int | None,
    gesture: str,
    failing: list[str],
) -> None:
    """The agent's watchers, its responsible person first among them, learn that its eval gate refused a
    `publication` or a `promotion`. In a transaction of its own: the request answers 409 and rolls back."""
    from ..db.session import session_scope
    from .agent_social import notify

    async with session_scope(orgs=[organisation.slug]) as side:
        await notify(side, agent, "eval_refused", actor, version=version, gesture=gesture, failing=failing)
