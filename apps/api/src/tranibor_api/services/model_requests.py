# SPDX-License-Identifier: Apache-2.0
"""What a project reaches, for a model asked for or listed with no agent (ADR 0384).

One rule for the list of usable models (`include=all`, S106-41) and for a request (S106-42, which adds the
rest of this module): they must answer the same, or the Library offers what the request route refuses.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.data_classes import DATA_CLASSES

from ..db.models import Agent, Organization, Project, ProjectAgent
from .data_policy_report import served_spec
from .data_reach import Reach, project_reach, reach_of


async def project_data_reach(session: AsyncSession, organisation: Organization, project: Project) -> Reach:
    """The highest class the project reaches: its floor, and what each agent it pins can reach, in the
    version the pin serves."""
    highest = project_reach(organisation, project)
    pins = (
        await session.execute(
            select(ProjectAgent, Agent)
            .join(Agent, Agent.id == ProjectAgent.agent_id)
            .where(ProjectAgent.project_id == project.id)
            .order_by(Agent.slug)
        )
    ).all()
    for pin, agent in pins:
        found = await served_spec(session, agent, pin)
        if found is None:
            continue
        version, spec = found
        reach = await reach_of(session, organisation, project, agent, version=version, spec=spec)
        if DATA_CLASSES.index(reach.data_class) > DATA_CLASSES.index(highest.data_class):
            highest = reach
    return highest
