# SPDX-License-Identifier: Apache-2.0
"""What an agent version reaches, in one place (ADR 0127).

A run's tool listing (`getRunTools`), its tool call (`callRunTool`) and the access endpoint
(`getAgentAccess`) all read `tool_reach`: the console cannot show what a run would not get.

A source whose list is PRESENT on the version is closed: the run is offered what the version names
AND what the project and the deployment allow, never more. An ABSENT list keeps the behaviour of a
version published before ADR 0127 (the project's). The frame (`choregos` server) and the connectors
the version names (`mcp_servers`, already closed by the broker) are not touched by the lists.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from copy import copy
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import OutpostStatus
from tranibor_core import ModelResolutionError, ModelResolver
from tranibor_core.models import BY_SIZE
from tranibor_core.permissions import Decision, decide

from ..catalogue import catalogue, expand_names, project_tools
from ..config import get_settings
from ..db.models import (
    Agent,
    AgentVersion,
    KnowledgeBase,
    ModelProfileRow,
    Project,
    ProjectAgent,
    Run,
)
from ..knowledge.access import served_to_project
from ..schemas.agents import (
    A2aRuntime,
    AgentAccess,
    AgentAccessItem,
    AgentAccessModel,
    AgentAccessOutpost,
    AgentAccessRule,
    AgentAccessTool,
    AgentComponent,
    AgentSpec,
    VoiceRuntime,
)
from . import outposts as outpost_registry
from . import web_fetch, web_search
from .agent_releases import served
from .broker import (
    BrokerTool,
    ProfileReport,
    broker_tools,
    profile_entries_of_spec,
    selection_of_spec,
    spec_of_run_in,
    tools_of_selection,
)
from .catalogue_rights import connectors_named
from .connector_persons import EVERY_GROUP, groups_of_run
from .extension_tools import extension_access, extension_tools
from .guardrails import guardrails_of
from .mcp_gateway import OUTPOST_TYPE
from .org_connector_access import may_use
from .permission_rules import levels_for, tool_call
from .web_caller import WebCaller

ExtensionTools = Callable[
    [AsyncSession, Run, Project, set[str]], Awaitable[dict[str, tuple[str, dict[str, Any]]]]
]


@dataclass
class ToolReach:
    """The tools a run of a version is offered, by source, and what the version names but will not get."""

    catalogue: list[Any] = field(default_factory=list)
    extensions: dict[str, tuple[str, dict[str, Any]]] = field(default_factory=dict)
    brokered: dict[str, BrokerTool] = field(default_factory=dict)
    fetch: bool = False
    search: bool = False
    #: The sources the version closes (`catalogue`, `extensions`, `web`).
    closed: frozenset[str] = frozenset()
    refused: list[AgentAccessTool] = field(default_factory=list)
    #: The operations the run would be offered but for a changed definition that awaits a person's review
    #: (`ProfileReport.held`), less those a `deny` rule forbids.
    held: dict[str, tuple[str, str]] = field(default_factory=dict)


async def spec_of_run(session: AsyncSession, run: Run, project: Project) -> dict[str, Any] | None:
    """The stored spec of the version a run of a registry agent runs, or of the draft a trial runs (S32-03,
    S91-28: a trial reaches the tools its draft names, as the version would); None for a run with neither
    (a playbook, a job step), whose tools are the project's as before. The broker's own lookup, so the
    listing, the access page and a call read the same spec."""
    return await spec_of_run_in(session, run, project.org_id)


def _tools_of(spec: dict[str, Any] | None) -> dict[str, Any]:
    tools = (spec or {}).get("tools")
    return tools if isinstance(tools, dict) else {}


#: A tool the project opens that the version closes its source to and does not name (S90-18).
LEFT_OUT = "the project opens it; the version does not name it"


def _refusal(name: str, source: str, reason: str) -> AgentAccessTool:
    return AgentAccessTool.model_validate(
        {"name": name, "source": source, "origin": "refused", "reason": reason}
    )


def _why_not_catalogue(name: str, config: dict[str, Any]) -> str:
    tool = next((o for o in catalogue().tools if o.name == name), None)
    if tool is None:
        return "not in the deployment catalogue"
    if tool.may_write:
        return "may write to a third party: only governed actions do"
    groups = [str(g) for g in config.get("groups") or []]
    if not tool.open_to(groups):
        return "reserved for groups the project does not belong to"
    return "the project's `tools` does not open it"


async def _restricted_connectors(
    session: AsyncSession, project: Project, selection: dict[str, Any], person: frozenset[str] | None
) -> list[AgentAccessTool]:
    """A refusal line for each named connector restricted to groups the run's person is not in (ADR 0279), or
    for a run with nobody behind it."""
    if not selection:
        return []
    meant = await connectors_named(session, project, selection)
    rows = [(name, instance.user_groups) for name, instance in meant.items()]
    why = "nobody acts for this run" if person is None else "the person this run acts for is not in them"
    return [
        _refusal(name, "connector", f"restricted to the groups {', '.join(sorted(groups))}: {why}")
        for name, groups in rows
        if not may_use(groups, person)
    ]


async def _task_need_tools(
    session: AsyncSession,
    run: Run,
    spec: dict[str, Any],
    project: Project,
    person: frozenset[str] | None = None,
) -> tuple[dict[str, Any], dict[str, BrokerTool]]:
    """A step of an assistant's task names NEEDS in its `mcp_servers`, as the installation's conversations do
    (ADR 0133 point 2): each bound need's read tools, `<need>__<operation>`, through the connector it is
    bound to. Any other run, and every entry that names no bound need, go the plain way."""
    from .conversation_needs import task_need_tools
    from .task_reads import task_run_of

    found = await task_run_of(session, run) if run.work_item_id else None
    if found is None:
        return spec, {}
    return await task_need_tools(session, found.installation.id, spec, project, person)


async def tool_reach(
    session: AsyncSession,
    run: Run,
    project: Project,
    spec: dict[str, Any] | None,
    *,
    list_extensions: ExtensionTools = extension_tools,
    include_writers: bool = False,
    everyone: bool = False,
) -> ToolReach:
    """What a run of `project` is offered given the stored `spec` of its agent version.

    `spec` None (no registry agent): the project's behaviour, nothing closed. `include_writers` is the
    direct call's (it answers a refused writer with the way out); the listing never offers a writer.
    `everyone` reads the connectors as a person of every group would (what a run CAN reach, ADR 0351 §4)."""
    from .recipe_tools import reach_of_run

    # A recipe's job step (ADR 0334 §1, §2): the reads it names that its person may call in Ask, and nothing
    # of the catalogue, of an extension or of the web. The permission rules' `deny` still takes a tool out.
    recipe = await reach_of_run(session, run, project, for_call=include_writers)
    if recipe is not None and project.app_person_id is not None:
        recipe = {}  # a person's own app runs no recipe's reads (ADR 0401)
    if recipe is not None:
        closed = ToolReach(brokered=recipe, closed=frozenset({"catalogue", "extensions", "web"}))
        await _without_the_denied(session, project, spec, closed)
        return closed
    tools = _tools_of(spec)
    config = project.config or {}
    allowed = [str(t) for t in config.get("tools") or []]
    groups = [str(g) for g in config.get("groups") or []]
    reach = ToolReach(
        closed=frozenset(k for k in ("catalogue", "extensions", "web") if tools.get(k) is not None)
    )

    offered = project_tools(allowed, groups, include_writers=include_writers)
    if "catalogue" in reach.closed:
        names, groupless = expand_names([str(t) for t in tools["catalogue"]])
        reach.refused = [
            _refusal(g, "catalogue", "no tool of the deployment catalogue is in this group")
            for g in groupless
        ]
        reach.catalogue = [o for o in offered if o.name in names]
        got = {o.name for o in reach.catalogue}
        reach.refused += [_refusal(o.name, "catalogue", LEFT_OUT) for o in offered if o.name not in names]
        reach.refused += [
            _refusal(n, "catalogue", _why_not_catalogue(n, config)) for n in sorted(names - got)
        ]
    else:
        reach.catalogue = offered

    listed = await list_extensions(session, run, project, {o.name for o in reach.catalogue})
    if "extensions" in reach.closed:
        named = {str(e) for e in tools["extensions"]}
        reach.extensions = {n: (e, t) for n, (e, t) in listed.items() if e in named}
        reach.refused += [
            _refusal(n, "extension", LEFT_OUT) for n, (e, _) in sorted(listed.items()) if e not in named
        ]
        from ..extensions import tool_providers

        installed = set(tool_providers())
        reach.refused += [
            _refusal(e, "extension", "no such extension is installed") for e in sorted(named - installed)
        ]
    else:
        reach.extensions = listed

    note = ProfileReport()
    if spec is not None:
        person = EVERY_GROUP if everyone else await groups_of_run(session, run, project)
        plain, from_needs = await _task_need_tools(session, run, spec, project, person)
        left_out: dict[str, str] = {}
        reach.brokered = await tools_of_selection(
            session,
            selection_of_spec(plain),
            project,
            profiles=profile_entries_of_spec(plain),
            report=note,
            left_out=left_out,
            person=person,
        )
        reach.refused += await _restricted_connectors(session, project, selection_of_spec(plain), person)
        reach.brokered.update(from_needs)
        reach.refused += [
            _refusal(name, "connector", why)
            for name, why in sorted(left_out.items())
            if name not in reach.brokered
        ]
    else:
        reach.brokered = await broker_tools(session, run, project, note, everyone=everyone)
    reach.held = note.held
    reach.refused += [
        _refusal(f"profile:{profile}", "connector", f"profile.unbound: {why}")
        for profile, why in sorted(note.unbound.items())
    ]
    reach.refused += [
        _refusal(tool, "connector", f"left out by the cap of {profile}")
        for profile, left in sorted(note.left_out.items())
        for tool in left
    ]

    web_named = {str(w) for w in tools["web"]} if "web" in reach.closed else {"fetch", "search"}
    for kind, module in (("fetch", web_fetch), ("search", web_search)):
        if kind not in web_named:
            continue
        ok = await (
            module.offered(session, WebCaller.for_run(run, project))
            if kind == "fetch"
            else module.offered(session, project)
        )
        if kind == "fetch":
            reach.fetch = ok
        else:
            reach.search = ok
        if not ok and "web" in reach.closed:
            why = (
                "the run's network allows no host"
                if kind == "fetch"
                else "no search backend serves the project"
            )
            reach.refused.append(_refusal(module.TOOL_NAME, "web", why))
    await _without_the_denied(session, project, spec, reach)
    if project.app_person_id is not None:
        # The connectors of its app and nothing else: a tool of the catalogue, of an extension or of the web
        # sends its arguments somewhere the person did not agree to (ADR 0401).
        reach.catalogue, reach.extensions, reach.fetch, reach.search = [], {}, False, False
    return reach


async def _without_the_denied(
    session: AsyncSession, project: Project, spec: dict[str, Any] | None, reach: ToolReach
) -> None:
    """A tool a `deny` rule forbids is not listed (ADR 0257 §5). Only the rule's form and name are read: a
    rule with a condition on the arguments is settled by the call, which reads the same rules again."""
    levels = await levels_for(session, project, spec)

    def denied(name: str, connector: tuple[str, str] | None = None) -> Decision | None:
        decision = decide(tool_call(name, connector, None), levels)
        return decision if decision.effect == "deny" else None

    for source, names in (
        ("catalogue", [o.name for o in reach.catalogue]),
        ("extension", list(reach.extensions)),
    ):
        for name in names:
            if (found := denied(name)) is not None:
                reach.refused.append(_refusal(name, source, f"denied by {found.sentence()}"))
    reach.catalogue = [o for o in reach.catalogue if denied(o.name) is None]
    reach.extensions = {n: v for n, v in reach.extensions.items() if denied(n) is None}
    for name, tool in list(reach.brokered.items()):
        if (found := denied(name, (tool.connector.type, tool.operation.name))) is not None:
            reach.refused.append(_refusal(name, "connector", f"denied by {found.sentence()}"))
            del reach.brokered[name]
    reach.held = {name: about for name, about in reach.held.items() if denied(name, about) is None}


# ───────────────────────────── the access endpoint ─────────────────────────────


async def version_of_project(session: AsyncSession, agent: Agent, project: Project) -> int:
    """The version a run of `project` takes: its pin, else its channel, else production (ADR 0071)."""
    pin = (
        await session.execute(
            select(ProjectAgent).where(
                ProjectAgent.project_id == project.id, ProjectAgent.agent_id == agent.id
            )
        )
    ).scalar_one_or_none()
    version, _, _ = served(
        agent, pin=pin, project_channel=project.agent_channel or "stable", work_item_id=None
    )
    if version is not None:
        return version
    latest = (
        await session.execute(
            select(AgentVersion.version)
            .where(AgentVersion.agent_id == agent.id)
            .order_by(AgentVersion.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return latest or 1


def _inherits_and_complete(spec: AgentSpec) -> tuple[list[AgentComponent], bool]:
    """ADR 0127 §7: what the version leaves to its project, and whether that is nothing."""
    if isinstance(spec.runtime, A2aRuntime):
        return [], True
    inherits: list[AgentComponent] = []
    if not spec.model:
        inherits.append("model")
    if isinstance(spec.runtime, VoiceRuntime):
        return inherits, not inherits
    tools = spec.tools
    if tools is None or tools.catalogue is None or tools.extensions is None or tools.web is None:
        inherits.append("tools")
    if spec.memories is None:
        inherits.append("memory")
    return inherits, not inherits


async def access_resolver(session: AsyncSession, org_id: str) -> ModelResolver:
    """The resolver `model_of` reads through: the platform's profiles and the organisation's catalogue, read
    once so that a report over many agents (S106-15) builds it once."""
    from .model_catalogue import load_policy

    rows = (
        (await session.execute(select(ModelProfileRow).where(ModelProfileRow.scope == "platform")))
        .scalars()
        .all()
    )
    return ModelResolver(
        gateway_url="",
        gateway_models=[],
        validated_backends={r.litellm_model: list(r.validated_backends or []) for r in rows},
        catalogue=await load_policy(session, org_id, project=None),  # `model_with` says which
    )


async def model_of(session: AsyncSession, spec: AgentSpec, project: Project) -> AgentAccessModel:
    return model_with(await access_resolver(session, project.org_id), spec, project)


def model_with(
    resolver: ModelResolver, spec: AgentSpec, project: Project, size: str = "M"
) -> AgentAccessModel:
    """The model a run of `spec` in `project` calls for a work item of `size` (`profile:by_size` tells the
    sizes apart; a named model does not)."""
    from .definitions import project_config

    if resolver.catalogue is not None:  # the one resolver of a report, read for this project (ADR 0384)
        catalogue = resolver.catalogue.for_project(project.slug)
        resolver = copy(resolver)
        resolver.catalogue = catalogue
    requested = spec.model or BY_SIZE
    origin = "agent" if spec.model else "project"
    config = project_config(project)
    try:
        resolved = resolver.resolve(
            requested, project=config, size=size, backend=spec.backend or config.agent.default_backend
        )
    except ModelResolutionError as error:
        return AgentAccessModel.model_validate(
            {"requested": requested, "origin": "refused", "reason": str(error)}
        )
    # ADR 0127, amendment of 2026-12-17 (#3208): a version's `profile:by_size` yields to the actor's model.
    reason = (
        None
        if spec.model and spec.model != BY_SIZE
        else "the workflow actor's `model`, else the platform's size profile"
    )
    return AgentAccessModel.model_validate(
        {"requested": requested, "resolved": resolved.litellm_model, "origin": origin, "reason": reason}
    )


async def _knowledge_of(session: AsyncSession, spec: AgentSpec, project: Project) -> list[AgentAccessItem]:
    items: list[AgentAccessItem] = []
    for ref in spec.knowledge:
        base = (
            await session.execute(
                select(KnowledgeBase).where(
                    KnowledgeBase.org_id == project.org_id, KnowledgeBase.slug == ref.slug
                )
            )
        ).scalar_one_or_none()
        reason = None
        if base is None:
            reason = "no such knowledge base in the organisation"
        elif not served_to_project(base, project.slug):
            reason = f"not served to the project (scope `{base.scope}`, status `{base.status}`)"
        items.append(
            AgentAccessItem.model_validate(
                {
                    "name": ref.slug,
                    "origin": "agent" if reason is None else "refused",
                    "mode": getattr(base, "mode", None),
                    "reason": reason,
                }
            )
        )
    return items


async def access_of(
    session: AsyncSession, agent: Agent, version: int, spec: AgentSpec, project: Project
) -> AgentAccess:
    """What `version` of `agent` reaches in `project`, from the function a run's tool listing reads."""
    access, _ = await access_and_reach(session, agent, version, spec, project)
    return access


async def access_and_reach(
    session: AsyncSession, agent: Agent, version: int, spec: AgentSpec, project: Project
) -> tuple[AgentAccess, ToolReach | None]:
    """`access_of`, with the `ToolReach` it was read from (None for a remote agent, offered none of our
    tools): the export (S90-20) reads each connector tool's policy and approvers from the same brokered
    tools the run is offered."""
    stored = spec.model_dump(mode="json")
    transient = Run(
        id="access-preview",
        project_id=project.id,
        agent_slug=agent.slug,
        agent_version=version,
        stage_input={},
    )
    inherits, complete = _inherits_and_complete(spec)
    remote = isinstance(spec.runtime, A2aRuntime)
    voice = isinstance(spec.runtime, VoiceRuntime)

    tools: list[AgentAccessTool] = []
    reach: ToolReach | None = None
    if not remote:
        from tranibor_tools_mcp.tools import TOOL_SCHEMAS

        reach = await tool_reach(session, transient, project, stored)
        if voice:
            reach = ToolReach(brokered=reach.brokered)
        tools += [
            AgentAccessTool.model_validate({"name": str(t["name"]), "source": "frame", "origin": "frame"})
            for t in TOOL_SCHEMAS
        ]

        def origin(source: str) -> str:
            return "agent" if source in reach.closed else "project"

        for tool in reach.catalogue:
            tools.append(_ok(tool.name, "catalogue", origin("catalogue"), "read"))
        for name, (extension, tool_) in reach.extensions.items():
            tools.append(_ok(name, "extension", origin("extensions"), extension_access(extension, tool_)))
        located = await _where_connectors_live(session, project, reach.brokered)
        for name, brokered in reach.brokered.items():
            entry = _ok(name, "connector", "agent", brokered.access)
            entry.outpost = located.get(brokered.connector.name)
            _what_binds(entry, brokered)
            tools.append(entry)
        for flag, name in ((reach.fetch, web_fetch.TOOL_NAME), (reach.search, web_search.TOOL_NAME)):
            if flag:
                tools.append(_ok(name, "web", origin("web"), "read"))
        tools += reach.refused
    access = AgentAccess(
        agent=agent.slug,
        version=version,
        project=project.slug,
        complete=complete,
        inherits=inherits,
        model=await model_of(session, spec, project),
        tools=tools,
        knowledge=[] if remote else await _knowledge_of(session, spec, project),
        guardrails=await guardrails_of(session, project, stored),
        memories=[]
        if remote or voice
        else [
            AgentAccessItem(
                name=f"{m.scope}:{m.slug}",
                origin="agent" if spec.memories is not None else "project",
                mode=m.mode,
            )
            for m in spec.effective_memories()
        ],
    )
    return access, reach


async def _where_connectors_live(
    session: AsyncSession, project: Project, brokered: dict[str, BrokerTool]
) -> dict[str, AgentAccessOutpost]:
    """Where the connectors at an outpost live, by connector name (ADR 0149 §10): the outpost, the
    alias, its status, and whether an instance that serves the alias polled lately.

    The outpost is the one the connector's row routes to, read among the project's organisation's
    own: a connector that routes to no outpost of it names none, whatever its configuration says. The
    presence is the route's own (`outposts.presence`), read once per outpost, however many tools of
    however many connectors live there. A direct connector is not in the answer."""
    connectors = {
        tool.connector.name: tool.connector
        for tool in brokered.values()
        if tool.connector.type == OUTPOST_TYPE
    }
    if not connectors:
        return {}
    found = await outpost_registry.outposts_by_id(
        session, project.org_id, (connector.outpost_id for connector in connectors.values())
    )
    # Outposts switched off on the deployment: nothing is handed to one, so none is online.
    switched_on = get_settings().outposts
    presences = {
        outpost_id: await outpost_registry.presence(session, outpost)
        for outpost_id, outpost in found.items()
        if switched_on
    }
    located: dict[str, AgentAccessOutpost] = {}
    for name, connector in connectors.items():
        endpoint = str((connector.config or {}).get("endpoint") or "")
        outpost = found.get(connector.outpost_id or "")
        there = presences.get(outpost.id) if outpost is not None else None
        located[name] = AgentAccessOutpost(
            name=outpost.slug if outpost is not None else None,
            endpoint=endpoint,
            status=OutpostStatus(outpost.status) if outpost is not None else None,
            online=there is not None and there.serves(endpoint),
        )
    return located


def _what_binds(entry: AgentAccessTool, tool: BrokerTool) -> None:
    """An offered connector tool's effects, every level's argument constraint and every level's approval
    condition (S90-18), each only when there is one, so an entry with none reads as it did; a condition is
    inert while the operation's policy already asks for every call."""
    entry.effects = list(tool.operation.effects or []) or None
    entry.constraints = [AgentAccessRule(level=c.level, rule=c.schema) for c in tool.constraints] or None
    entry.conditions = [
        AgentAccessRule(level=c.level, rule=c.schema, inert=tool.needs_approval) for c in tool.conditions
    ] or None


def _ok(name: str, source: str, origin: str, access: str) -> AgentAccessTool:
    return AgentAccessTool.model_validate(
        {"name": name, "source": source, "origin": origin, "access": access}
    )
