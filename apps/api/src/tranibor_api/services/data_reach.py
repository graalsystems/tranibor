# SPDX-License-Identifier: Apache-2.0
"""The data class an agent can reach in a project, and the source that raises it (ADR 0351 §4).

The class is **static**: the highest class among the project's floor, the connectors and operations the agent
CAN call, and the knowledge bases it CAN read, never among what it has read; a model cannot change in the
middle of a run, so a rule that waited for the data would come too late. It reads the tools through the one
resolution a run's tool listing and `GET …/agents/{slug}/access` share (`agent_reach.tool_reach`), for a
person of every group: who starts the run does not move its class.

Web search and web fetch are `public` and never raise it. A tool of the deployment's own catalogue or of an
extension carries no class (ADR 0351 names four kinds of sources, and these are not among them).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.data_classes import DATA_CLASSES

from ..db.models import Agent, KnowledgeBase, Organization, Project, Run
from ..knowledge.access import served_to_project
from . import data_classes as classes

if TYPE_CHECKING:
    from ..schemas.agents import AgentSpec
    from .broker import BrokerTool

#: What a `Reach` names as its source.
PROJECT = "project"
CONNECTOR = "connector"
OPERATION = "operation"
KNOWLEDGE_BASE = "knowledge_base"
DEFAULT = "default"

#: The two sentences that name the sources nobody configured one by one.
PROJECT_FLOOR = "the project's minimum data class"
ORGANISATION_DEFAULT = "the organisation's default data class"


@dataclass(frozen=True)
class Reach:
    """The class of what an (agent, project) can reach, and what raises it.

    `raised_by` is a phrase ready for `data_classes.refusal(..., source=...)`: "the connector `hr-suite`"."""

    data_class: str
    raised_by: str | None
    raised_by_kind: str


@dataclass(frozen=True)
class _Source:
    data_class: str
    label: str
    kind: str


def _highest(sources: list[_Source]) -> Reach:
    """The highest class; the first source of that class names it (the order the sources were given in)."""
    top = sources[0]
    for source in sources[1:]:
        if DATA_CLASSES.index(source.data_class) > DATA_CLASSES.index(top.data_class):
            top = source
    return Reach(top.data_class, top.label, top.kind)


def _floor(project: Project, default: str) -> _Source:
    klass, where = classes.project_floor(project.config, default)
    if where == classes.PROJECT:
        return _Source(klass, PROJECT_FLOOR, PROJECT)
    return _Source(klass, ORGANISATION_DEFAULT, DEFAULT)


def _connector_sources(tools: list[BrokerTool], default: str) -> list[_Source]:
    """One source per connector, by name: the highest class among the operations the agent can call (a
    connector the agent reaches through one operation is not raised by its other, ungranted ones)."""
    by_connector: dict[str, list[BrokerTool]] = {}
    for tool in tools:
        by_connector.setdefault(tool.connector.name, []).append(tool)
    out: list[_Source] = []
    for name in sorted(by_connector):
        best: _Source | None = None
        for tool in sorted(by_connector[name], key=lambda t: t.operation.name):
            klass, where = classes.operation_class(tool.operation, tool.connector, default)
            own, _ = classes.connector_class(tool.connector, default)
            # An operation with a class of its own is named; one that follows its connector is the connector.
            label, kind = (
                (f"the operation `{tool.operation.name}` of the connector `{name}`", OPERATION)
                if where in (classes.ADMINISTRATOR, classes.DECLARED) and klass != own
                else (f"the connector `{name}`", CONNECTOR)
            )
            if best is None or DATA_CLASSES.index(klass) > DATA_CLASSES.index(best.data_class):
                best = _Source(klass, label, kind)
        assert best is not None
        out.append(best)
    return out


async def _knowledge_sources(
    session: AsyncSession, project: Project, spec: dict[str, Any] | None, default: str
) -> list[_Source]:
    slugs = sorted(
        {
            str(ref["slug"])
            for ref in (spec or {}).get("knowledge") or []
            if isinstance(ref, dict) and ref.get("slug")
        }
    )
    if not slugs:
        return []
    bases = (
        (
            await session.execute(
                select(KnowledgeBase).where(
                    KnowledgeBase.org_id == project.org_id, KnowledgeBase.slug.in_(slugs)
                )
            )
        )
        .scalars()
        .all()
    )
    out: list[_Source] = []
    for base in sorted(bases, key=lambda b: b.slug):
        if not served_to_project(base, project.slug):
            continue  # a base the project is not served is not read: `/access` refuses it too
        klass, where = classes.knowledge_base_class(base, default)
        what = "the restricted knowledge base" if where == classes.RESTRICTED else "the knowledge base"
        out.append(_Source(klass, f"{what} `{base.slug}`", KNOWLEDGE_BASE))
    return out


def _spec_dict(spec: AgentSpec | dict[str, Any] | None) -> dict[str, Any] | None:
    if spec is None or isinstance(spec, dict):
        return spec
    return spec.model_dump(mode="json")


async def _reach(
    session: AsyncSession,
    organisation: Organization,
    project: Project,
    run: Run,
    spec: dict[str, Any] | None,
    *,
    extra_tools: list[BrokerTool] | None = None,
    subject: Project | None = None,
) -> Reach:
    from .agent_reach import tool_reach

    default = classes.default_class(organisation.settings)
    reach = await tool_reach(session, run, project, spec, everyone=True)
    tools = [*reach.brokered.values(), *(extra_tools or [])]
    sources = [
        _floor(project, default),
        *([_floor(subject, default)] if subject is not None else []),
        *_connector_sources(tools, default),
        *await _knowledge_sources(session, project, spec, default),
    ]
    return _highest(sources)


def _preview_run(project: Project, agent: Agent | str, version: int | None) -> Run:
    """The run `GET …/agents/{slug}/access` reads the tools through: it is never added to a session."""
    return Run(
        id="access-preview",
        project_id=project.id,
        agent_slug=agent if isinstance(agent, str) else agent.slug,
        agent_version=version,
        stage_input={},
    )


async def reach_of(
    session: AsyncSession,
    organisation: Organization,
    project: Project,
    agent: Agent | str,
    *,
    version: int | None = None,
    spec: AgentSpec | dict[str, Any] | None = None,
) -> Reach:
    """The class an agent version can reach in `project`, and what raises it. `agent` is the row or its slug.

    `spec` is the version's stored spec (its `mcp_servers` and `knowledge` are what is reached); without one
    the project's own behaviour is read, as `/access` reads it. With nothing reachable the answer is the
    project's floor, or the organisation's default class."""
    return await _reach(
        session, organisation, project, _preview_run(project, agent, version), _spec_dict(spec)
    )


async def conversation_reach(
    session: AsyncSession,
    organisation: Organization,
    project: Project,
    agent: Agent | str,
    *,
    version: int | None = None,
    spec: AgentSpec | None = None,
    installation_id: str | None = None,
    subject: Project | None = None,
) -> Reach:
    """The class of an Ask conversation: at least the organisation's default (what a person types is not
    classified, ADR 0351 §5) and the floor of `subject`, the team project it is about (S106-45), raised by
    what the assistant can reach, its needs bound to connectors included.

    Read again at every turn: nothing is kept between two of them."""
    needs: list[BrokerTool] = []
    if installation_id is not None and spec is not None:
        from .conversation_needs import tools_reachable_by_needs

        needs = await tools_reachable_by_needs(session, installation_id, spec, project)
    return await _reach(
        session,
        organisation,
        project,
        _preview_run(project, agent, version),
        _spec_dict(spec),
        extra_tools=needs,
        subject=subject,
    )


async def run_reach(session: AsyncSession, organisation: Organization, project: Project, run: Run) -> Reach:
    """The class a real run can reach: the orchestrator's door to the same computation. The run's agent
    version (or the draft a trial runs) names what is reached;
    a run with neither reaches the project's own."""
    from .agent_reach import spec_of_run

    return await _reach(session, organisation, project, run, await spec_of_run(session, run, project))


def project_reach(organisation: Organization, project: Project) -> Reach:
    """The class of a use with no agent behind it (a code session: the person's own tool reaches the project
    through their token, no connector is granted to it): the project's floor, else the default."""
    default = classes.default_class(organisation.settings)
    return _highest([_floor(project, default)])
