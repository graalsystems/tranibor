# SPDX-License-Identifier: Apache-2.0
"""What an installed assistant is made of (S63-88): its plugin, the agent its conversations run with the
model the gateway resolves, the caps and limits in force, and the guardrails a conversation runs under.

A conversation runs in its person's own space (ADR 0134), so the agent's version, its model and its
guardrails are read where the CALLER's conversations would run: their personal space. It is looked up,
never created by this read; without one, only what does not depend on a project is told.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AssistantInstallation, Organization, User
from ..rbac import Principal
from ..schemas.assistants import AssistantMadeOf, AssistantMadeOfAgent
from .agent_reach import model_of
from .agents import AgentUnavailable, resolve_agent
from .assistant_access import caps_of, conversation_policy
from .assistants import manifest
from .guardrails import guardrails_of, of_a_discussion
from .spaces import space_of


async def made_of(
    session: AsyncSession, principal: Principal, organisation: Organization, row: AssistantInstallation
) -> AssistantMadeOf:
    document = await manifest(session, row)
    found = AssistantMadeOf(
        plugin=row.plugin,
        plugin_version=row.plugin_version,
        caps=caps_of(document, row),
        conversation=conversation_policy(document, row),
    )
    agent_slug = str((document or {}).get("agent") or "")
    if not agent_slug:
        return found
    user = await session.get(User, principal.user_id) if principal.user_id else None
    if user is None or user.is_service:
        # A machine account has no space to resolve the agent in: the slug alone.
        found.agent = AssistantMadeOfAgent(slug=agent_slug)
        return found
    space = await space_of(session, organisation, user)
    found.space = space.slug
    try:
        resolved = await resolve_agent(session, organisation.id, space.id, agent_slug)
    except AgentUnavailable as refused:
        found.agent = AssistantMadeOfAgent(slug=agent_slug, refused=str(refused))
        return found
    found.agent = AssistantMadeOfAgent(
        slug=agent_slug,
        version=resolved.version,
        model=await model_of(session, resolved.spec, space),
        run_budget_usd=resolved.spec.budget.run_usd,
    )
    found.guardrails = of_a_discussion(
        await guardrails_of(session, space, resolved.spec.model_dump(mode="json"))
    )
    return found
