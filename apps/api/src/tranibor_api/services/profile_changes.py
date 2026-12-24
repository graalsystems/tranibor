# SPDX-License-Identifier: Apache-2.0
"""The model behind a profile changed: who is told, and which test results predate it.

A published agent names a profile (`profile:strong`, or `profile:by_size`), not a model. Mapping the
profile to another model, for one project or for the whole organisation's tiers, changes what the agent
calls without publishing anything. Nothing is retested here: the responsible person is told, and a live
evaluation that ran on another model says so.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ProjectConfig
from tranibor_core import utcnow
from tranibor_core.models import BY_SIZE, BY_SIZE_MAP, PROFILE_PREFIX, ModelResolver

from ..db.models import Agent, AgentVersion, Project, ProjectAgent, Run
from ..rbac import Principal
from ..schemas import AgentSpec
from .agent_social import notify
from .definitions import project_config

#: A shared agent with no pin is a project's when it ran there within this long.
USED_WITHIN = timedelta(days=90)


@dataclass(frozen=True, slots=True)
class ProjectChange:
    """A project's configuration before and after a change (the same twice when only the tiers moved)."""

    project: Project
    before: ProjectConfig
    after: ProjectConfig


def profiles_of(spec: AgentSpec) -> set[str]:
    """The profiles a run of `spec` may resolve; none when the revision names a model."""
    requested = spec.model or BY_SIZE
    if requested == BY_SIZE:
        return {name for name, _ in BY_SIZE_MAP.values()}
    if requested.startswith(PROFILE_PREFIX):
        return {requested.removeprefix(PROFILE_PREFIX)}
    return set()


async def ran_on_another_model(
    session: AsyncSession, project: Project, spec: AgentSpec, models: Sequence[str]
) -> bool:
    """Is one of the models that ran no longer behind any profile of `spec` in this project?"""
    names = profiles_of(spec)
    if not names or not models:
        return False
    # Imported here: `agent_reach` imports the releases, which import the evaluations, which import this.
    from .agent_reach import access_resolver

    resolver = await access_resolver(session, project.org_id)
    config = project_config(project)
    now = {resolver.model_behind(name, config) for name in names}
    return any(model not in now for model in models)


async def _published(session: AsyncSession, org_id: str) -> list[Agent]:
    """The published agents somebody answers for."""
    rows = await session.execute(
        select(Agent)
        .where(
            Agent.org_id == org_id,
            Agent.stable_version.is_not(None),
            Agent.owner_id.is_not(None),
            Agent.status == "active",
        )
        .order_by(Agent.slug)
    )
    return [agent for agent in rows.scalars() if agent.lifecycle != "retired"]


async def _relations(
    session: AsyncSession, agents: list[Agent], project_ids: list[str]
) -> dict[tuple[str, str], int]:
    """(agent id, project id) → the revision the project runs, for every agent the project uses."""
    by_slug = {agent.slug: agent for agent in agents}
    by_id = {agent.id: agent for agent in agents}
    used: dict[tuple[str, str], int] = {}
    ran = await session.execute(
        select(Run.agent_slug, Run.project_id)
        .where(
            Run.project_id.in_(project_ids),
            Run.agent_slug.in_(list(by_slug)),
            Run.created_at >= utcnow() - USED_WITHIN,
        )
        .distinct()
    )
    for slug, project_id in ran.tuples():
        if slug is not None:
            used[(by_slug[slug].id, project_id)] = by_slug[slug].stable_version or 0
    for agent in agents:
        if agent.project_id in project_ids:
            used[(agent.id, agent.project_id or "")] = agent.stable_version or 0
    pins = await session.execute(
        select(ProjectAgent).where(
            ProjectAgent.project_id.in_(project_ids), ProjectAgent.agent_id.in_(list(by_id))
        )
    )
    for pin in pins.scalars():
        agent = by_id[pin.agent_id]
        channel = agent.candidate_version if pin.channel == "candidate" else agent.stable_version
        used[(agent.id, pin.project_id)] = pin.version or channel or agent.stable_version or 0
    return used


async def tell_authors(
    session: AsyncSession,
    actor: Principal,
    org_id: str,
    changes: Sequence[ProjectChange],
    before: ModelResolver,
    after: ModelResolver,
    *,
    organisation_wide: bool,
) -> None:
    """Tell the responsible person of every published agent whose profile now names another model.

    After a project's own change, only the agents that project uses (its own, pinned, or run there
    lately). After a change of the organisation's tiers, any shared agent may meet it, used or not."""
    agents = await _published(session, org_id)
    if not agents or not changes:
        return
    used = await _relations(session, agents, [c.project.id for c in changes])
    wanted: dict[tuple[str, str], int] = {}
    for agent in agents:
        for change in changes:
            key = (agent.id, change.project.id)
            if key in used:
                wanted[key] = used[key]
            elif organisation_wide and agent.project_id is None:
                wanted[key] = agent.stable_version or 0
    rows = await session.execute(
        select(AgentVersion).where(AgentVersion.agent_id.in_([agent_id for agent_id, _ in wanted]))
    )
    specs = {(row.agent_id, row.version): row.spec for row in rows.scalars()}
    for agent in agents:
        changed: set[str] = set()
        for change in changes:
            spec = specs.get((agent.id, wanted.get((agent.id, change.project.id), 0)))
            if spec is None:
                continue
            changed |= {
                name
                for name in profiles_of(AgentSpec.model_validate(spec))
                if before.model_behind(name, change.before) != after.model_behind(name, change.after)
            }
        if not changed:
            continue
        detail = ", ".join(sorted(changed))
        if not organisation_wide:
            detail += f" in {changes[0].project.slug}"
        await notify(session, agent, "model_changed", actor, only=agent.owner_id, reason=detail)
