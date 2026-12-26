# SPDX-License-Identifier: Apache-2.0
"""An agent named with `@` (ADR 0362 §10): the agents `listAgents` shows the person (`visible_clause`),
described under `require_read`, which audits the read of another person's personal agent (ADR 0348 §13).
Never its instructions, its network or what it was asked to remember."""

from __future__ import annotations

from typing import Any

from sqlalchemy import case, or_, select

from ...db.models import Agent, AgentVersion, Project
from ..agent_access import require_read
from ..agent_governance import PERSONAL, is_member, subject_of, visible_clause
from .base import Asker, Named, NamedKind, Query
from .matching import contains
from .ranking import beginning_first, best, bounded, listed, rank, title_of, words_of


async def _agents(who: Asker, *where: Any, order: tuple[Any, ...] = (), limit: int = 1) -> list[Agent]:
    if not is_member(who.principal, who.organisation.slug):
        return []
    rows = await who.session.execute(
        select(Agent)
        .where(
            Agent.org_id == who.organisation.id,
            await visible_clause(who.session, who.principal, who.organisation),
            *where,
        )
        .order_by(*order, Agent.updated_at.desc(), Agent.slug)
        .limit(limit)
    )
    return list(rows.scalars())


async def _named(who: Asker, agent: Agent) -> Named:
    project = await who.session.get(Project, agent.project_id) if agent.project_id else None
    # What another person's personal agent is shows on its own page alone, where the read is audited.
    foreign = agent.scope == PERSONAL and agent.owner_id != who.principal.user_id
    return Named(
        "agent",
        agent.slug,
        title_of(agent.display_name or agent.slug),
        None if foreign else (title_of(agent.description) if agent.description else None),
        project.slug if project is not None else None,
        row=agent,
    )


class _Agents:
    kind = "agent"
    inside: frozenset[str] = frozenset()
    reader: str | None = None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        words = words_of(query)
        columns = (Agent.display_name, Agent.slug)
        order: list[Any] = [beginning_first(words, *columns)] if words else []
        if who.project is not None:
            order.append(case((Agent.project_id == who.project.id, 0), else_=1))
        where = [contains(words, *columns)] if words else []
        found = await _agents(who, *where, order=tuple(order), limit=query.limit + 1)
        ranked = [(rank(words, a.display_name, a.slug) or 0, await _named(who, a)) for a in found]
        return best(ranked, query.limit)

    async def resolve(self, who: Asker, ref: str) -> Named | None:
        found = await _agents(who, or_(Agent.id == ref, Agent.slug == ref), limit=2)
        # A slug wins over another agent's id of the same text.
        found.sort(key=lambda agent: agent.slug != ref)
        return await _named(who, found[0]) if found else None

    async def describe(self, who: Asker, named: Named) -> str:
        agent: Agent = named.row
        org = who.organisation.slug
        subject = await subject_of(who.session, agent)
        versions = select(AgentVersion).where(AgentVersion.agent_id == agent.id)
        if agent.stable_version is not None:
            versions = versions.where(AgentVersion.version == agent.stable_version)
        ordered = versions.order_by(AgentVersion.version.desc()).limit(1)
        version = (await who.session.execute(ordered)).scalar_one_or_none()
        number = version.version if version is not None else None
        await require_read(who.session, who.principal, org, agent, subject, read="definition", version=number)
        said = [f"Agent `{agent.slug}`: {title_of(agent.display_name or agent.slug)} ({agent.lifecycle})."]
        if agent.description:
            said.append(agent.description)
        if version is None:
            said.append("No version yet.")
        else:
            spec = version.spec or {}
            tools = spec.get("tools") or {}
            named_tools = [
                str(name) for source in ("catalogue", "extensions", "web") for name in tools.get(source) or []
            ]
            for server in spec.get("mcp_servers") or []:
                of = server.get("connector") or server.get("profile")
                for tool in server.get("tools") or []:
                    named_tools.append(f"{of}.{tool if isinstance(tool, str) else tool.get('name')}")
            said.append(f"Version in production: {version.version}.")
            said.append(f"Tools: {listed(named_tools)}.")
            skills = [str(skill.get("slug")) for skill in spec.get("skills") or []]
            said.append(f"Skills: {listed(skills)}.")
        return bounded("\n".join(said))


KIND: NamedKind = _Agents()
