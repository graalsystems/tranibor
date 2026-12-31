# SPDX-License-Identifier: Apache-2.0
"""The broker (ADR 0034): what a run reaches of the organisation's connectors, and how.

An agent never receives an MCP server's key or its address: it names a tool
(`<connector>__<operation>`), the `choregos-tools` side-car forwards it to `/internal`, and the
platform makes the call with THE CONNECTOR's key, resolved here. The run's token stays the only
credential in the pod; the server's key reaches the server, never the pod.

What a run sees is the intersection of four decisions:
- the SELECTION of its agent: the version names its servers (`mcp_servers`) and, where needed, tool
  patterns (ADR 0033) — an agent that does not name a connector sees nothing of it;
- the ACTIVATION by the organisation: the effective policy must be `allowed` — `approval` goes
  through a governed action (ADR 0035), `forbidden` does not exist for the run;
- the operation's GROUPS, which must intersect the project's (none: all);
- what the PROJECT tightens.

This module was `services/courtier.py` (ADR 0034, ADR 0046); the former path is gone.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role
from tranibor_core import telemetry
from tranibor_core.argument_grants import conditional_policy, interpolate, narrowed, violation
from tranibor_core.connector_names import profile_implementers
from tranibor_core.gates import INSTANCE_TOOL_SEPARATOR
from tranibor_core.mcp import data_once, serializes
from tranibor_core.temporal_connection import organisation_scope
from tranibor_core.tool_schemas import concise

if TYPE_CHECKING:
    from ..schemas.actions import ApprovalSpec
    from .actions import Decider

from ..db.models import (
    AgentVersion,
    ConnectorOperation,
    Organization,
    OrgConnector,
    Project,
    ProjectOperationPolicy,
    Run,
)
from ..db.session import outside_the_transaction
from . import member_secrets
from .catalogue_rights import (
    SELECTED_PROJECTS,
    connectors_named,
    enabled_ids,
    not_reserved,
    personal_floor,
    serves,
)
from .connected_accounts import NOT_CONNECTED, AccountNotConnected, connect_url, consented_token
from .connectors import declared_operation, held_back, human_floor, outside_a_transition, stricter
from .identity_exchange import (
    UNAVAILABLE,
    USER_CONSENT,
    USER_EXCHANGE,
    Acting,
    IdentityUnavailable,
    SignInAgain,
    exchanged_token,
)
from .mcp_gateway import RouteRefusal, connector_client, route_of, tool_error
from .mcp_gateway_identity import identity_of_run
from .mcp_interfaces import for_the_model, interfaces_on
from .org_connector_access import may_use
from .platform_network import (
    WHERE,
    PlatformNetworkRefused,
    PlatformRateLimited,
    enforce_connector_call,
)

__all__ = [
    "SEPARATOR",
    "TRUNCATED",
    "ArgumentConstraint",
    "ArgumentsOutsideGrant",
    "ArgumentsRefused",
    "BrokerTool",
    "ProfileEntry",
    "ProfileReport",
    "bounded_payload",
    "bounded_result",
    "broker_tools",
    "call",
    "call_id",
    "check_arguments",
    "is_job_step",
    "output_refusal",
    "profile_entries_of_spec",
    "propose_call",
    "proposer_of",
    "readable_text",
    "result_limit",
    "result_text",
    "selection_of_spec",
    "session_text",
    "spec_of_run_in",
    "tools_of_selection",
    "write_through_action",
]

#: `<instance>__<tool>`: the core's name for it, which `tool_called` reads too (#2502).
SEPARATOR = INSTANCE_TOOL_SEPARATOR
#: The namespace of the ids of a write a run calls: the same call (run, tool, arguments) is the same
#: action — an agent that repeats it does not make the write twice.
_CALL_NAMESPACE = uuid.UUID("6b3f0f3e-6c0e-4f0a-9a52-0e3c8f1d2b41")


@dataclass(frozen=True)
class ArgumentConstraint:
    """What one level binds of a call's arguments (S60-06, ADR 0128): `agent` (the version's grant),
    `organisation` (the operation's rule) or `project` (what the project narrows). `schema` has its
    `{project}` placeholders already replaced."""

    level: Literal["agent", "organisation", "project"]
    schema: dict[str, Any]


@dataclass(frozen=True)
class ApprovalCondition:
    """When one level asks a person for a call (ADR 0250): `plugin` (the server's or the type's floor),
    `organisation`, `project` or `agent`. `schema` has its `{project}` placeholders already replaced."""

    level: Literal["plugin", "organisation", "project", "agent"]
    schema: dict[str, Any]


@dataclass(frozen=True)
class BrokerTool:
    name: str
    connector: OrgConnector
    operation: ConnectorOperation
    #: `approval`: the call PROPOSES a governed action (ADR 0035) instead of reaching the server.
    needs_approval: bool = False
    #: Every level's constraint on the call's arguments: ALL must pass, on top of the operation's own
    #: input schema (intersection, S60-06).
    constraints: tuple[ArgumentConstraint, ...] = ()
    #: Every level's condition (ADR 0250): ANY that matches a call's arguments sends THAT call to a person
    #: (union). Moot while `needs_approval`, which already asks for every call.
    conditions: tuple[ApprovalCondition, ...] = ()
    #: The connector name the selection asked for, and the tool's name starts with: a reserved instance's
    #: `serves_as` (ADR 0393), never its own name then, which is often a customer's.
    asked: str = ""

    @property
    def conditional(self) -> bool:
        """Some calls need a person, depending on their arguments (ADR 0250)."""
        return bool(self.conditions) and not self.needs_approval

    def approval_for(self, arguments: dict[str, Any]) -> dict[str, str] | None:
        """Why THIS call needs a person — `{level, path}`: the level whose condition matched and what made
        it match —, or `None` when the operation's policy decides it (ADR 0250 §4, `conditional_policy`)."""
        policy, why = conditional_policy(
            "approval" if self.needs_approval else "allowed",
            [(condition.level, condition.schema) for condition in self.conditions],
            arguments,
        )
        return why if policy == "approval" else None

    @property
    def is_write(self) -> bool:
        """A WRITE operation: even when allowed, it goes through a governed action (#241)."""
        return self.operation.access == "write"

    @property
    def access(self) -> Literal["read", "write", "approval"]:
        """What calling it does (ADR 0122): `approval` proposes an action a person decides — a read
        under approval too —, `write` plays a governed action, `read` reads."""
        if self.needs_approval:
            return "approval"
        return "write" if self.is_write else "read"

    def announcement(self, *, keep_confirm: bool = False) -> dict[str, Any]:
        """The MCP format the side-car serves to the agent. `readOnlyHint` is MCP's own annotation:
        true only when a call reads, never for a proposal, which writes into the inbox. The connector's
        confirm argument is never offered (ADR 0290); `keep_confirm` is for Ask, which hides it itself."""
        description = self.operation.description or self.operation.name
        if self.needs_approval:
            description += " — needs a human approval: calling it proposes the action, it does not run it"
        elif self.conditional:
            # The model is told before it calls (ADR 0250 §5): which calls a person decides.
            conditions = "; ".join(
                f"{c.level}: {json.dumps(c.schema, sort_keys=True, ensure_ascii=False)}"
                for c in self.conditions
            )
            description += (
                " — needs a human approval when its arguments match the condition below: such a call proposes"
                " the action, it does not run it. Condition (JSON Schema, any level that matches): "
                f"{conditions}"
            )
        elif self.is_write:
            description += " — runs as a governed action: journaled, done once, undone if a later step fails"
        # Shown shorter than it is stored; a call is checked against the stored one (`check_arguments`).
        schema = narrowed(concise(self.operation.input_schema), [c.schema for c in self.constraints])
        if not keep_confirm and (confirms := two_step_argument(self)) is not None:
            # ADR 0290: the confirm argument is the platform's, never the model's: it is not offered.
            schema = without_property(schema, confirms)
            description += "; the platform sets the server's own confirmation when the call is allowed"
        return {
            "name": self.name,
            # The organisation's own name for it too (ADR 0292), so a question that says it finds the tools.
            # Never the server's announced title: no digest guards it, as one does the operations.
            "description": f"[{announced_name(self.connector)}] {description}",
            # What the model reads is what the broker enforces: the operation's schema AND the bounds.
            "inputSchema": schema,
            "annotations": {"readOnlyHint": self.access == "read" and not self.conditional},
        }


def announced_name(connector: Any) -> str:
    """`Keystone, ophelie` when the organisation renamed the connector, else its technical name."""
    title = getattr(connector, "title", None)
    return f"{title}, {connector.name}" if title and title != connector.name else str(connector.name)


def is_job_step(run: Run) -> bool:
    """Whether a run is a job step (ADR 0056): the orchestrator wrote `backend: job` and the job's
    spec in its StageInput when it prepared it (`prepare_job`), and the run cannot rewrite either."""
    return run.backend == "job" and isinstance((run.stage_input or {}).get("job"), dict)


async def _selection_of_run(session: AsyncSession, run: Run, org_id: str) -> dict[str, list[str]]:
    """{connector: patterns} that the run's agent version, or its trial's draft, names; nothing without
    either."""
    if is_job_step(run):
        job = (run.stage_input or {})["job"]
        # A job (ADR 0056) names its operations in the workflow (`tools:`), reviewed with it; the
        # orchestrator copied them into the run's StageInput, which the run cannot rewrite.
        return {str(c): [str(m) for m in patterns or []] for c, patterns in (job.get("tools") or {}).items()}
    # As for the gate (S18-06): a server named without a pattern opens NOTHING; everything is `*`,
    # written — an agent version says what it takes, it does not take it by omission.
    return selection_of_spec(await spec_of_run_in(session, run, org_id))


async def spec_of_run_in(session: AsyncSession, run: Run, org_id: str) -> dict[str, Any] | None:
    """The spec whose tools a run reaches: the draft a trial runs (S32-03, S91-28), as the orchestrator
    wrote it from what the API checked, or the version of the run's registry agent; None for neither. A
    slug is unique per organisation only: the lookup is scoped to the run's."""
    if run.trial_spec is not None:
        return run.trial_spec
    if not run.agent_slug or not run.agent_version:
        return None
    from ..db.models import Agent

    return (
        await session.execute(
            select(AgentVersion.spec)
            .join(Agent, Agent.id == AgentVersion.agent_id)
            .where(
                Agent.org_id == org_id,
                Agent.slug == run.agent_slug,
                AgentVersion.version == run.agent_version,
            )
        )
    ).scalar_one_or_none()


#: What a version grants of a connector: a pattern, or `{name, arguments}` to bind the call (S60-06).
Selection = dict[str, list[Any]]


def _pattern(grant: Any) -> str:
    return str(grant.get("name") or "") if isinstance(grant, dict) else str(grant)


def selection_of_spec(spec: dict[str, Any] | None) -> Selection:
    """{connector: grants} a version's `mcp_servers` names (see `_selection_of_run`): a grant is a
    pattern, or `{name, arguments}` when it binds the call's arguments."""
    selection: Selection = {}
    for server in (spec or {}).get("mcp_servers") or []:
        if isinstance(server, dict) and server.get("connector"):
            selection[str(server["connector"])] = [
                m if isinstance(m, dict) else str(m) for m in server.get("tools") or []
            ]
    return selection


@dataclass(frozen=True)
class ProfileEntry:
    """An `mcp_servers` entry that names a profile instead of a connector (ADR 0224 §4)."""

    profile: str
    grants: tuple[Any, ...]


@dataclass
class ProfileReport:
    """What resolving the profile entries left unsaid in the tools: the profiles that opened nothing, and
    the tools the cap left out (`<instance>__<tool>`), by profile."""

    unbound: dict[str, str] = field(default_factory=dict)
    left_out: dict[str, list[str]] = field(default_factory=dict)
    #: The operations the selection names and nothing else closes, whose changed definition awaits a person's
    #: review (ADR 0254 §3): `<instance>__<operation>` to the connector's type and the operation's name.
    held: dict[str, tuple[str, str]] = field(default_factory=dict)


def profile_entries_of_spec(spec: dict[str, Any] | None) -> list[ProfileEntry]:
    """The profile entries a version's `mcp_servers` names (`selection_of_spec` has the connector ones)."""
    return [
        ProfileEntry(str(server["profile"]), tuple(server.get("tools") or []))
        for server in (spec or {}).get("mcp_servers") or []
        if isinstance(server, dict) and server.get("profile")
    ]


async def broker_tools(
    session: AsyncSession,
    run: Run,
    project: Project,
    report: ProfileReport | None = None,
    *,
    everyone: bool = False,
) -> dict[str, BrokerTool]:
    """The tools a run reaches. `everyone` reads them as if the person behind the run carried every group:
    what the run CAN reach whoever starts it (the data class of a run, ADR 0351 §4)."""
    from .connector_persons import EVERY_GROUP, groups_of_run

    selection = await _selection_of_run(session, run, project.org_id)
    entries = [] if is_job_step(run) else await _profile_entries_of_run(session, run, project.org_id)
    # ADR 0279: the person the run acts for decides which restricted connectors it reaches.
    person = EVERY_GROUP if everyone else await groups_of_run(session, run, project)
    return await tools_of_selection(
        session, selection, project, profiles=entries, report=report, person=person
    )


async def profiles_of_run(
    session: AsyncSession,
    run_id: str,
    project: Project,
    entries: Sequence[ProfileEntry],
    report: ProfileReport,
) -> None:
    """What a run's profile entries open, for the journal of its page: read for the person the run acts for
    (ADR 0279), so a connector restricted to groups is not told as unbound to a member."""
    from .connector_persons import groups_of_run

    run = await session.get(Run, run_id)
    person = await groups_of_run(session, run, project) if run is not None else None
    await tools_of_selection(session, {}, project, profiles=entries, report=report, person=person)


async def _profile_entries_of_run(session: AsyncSession, run: Run, org_id: str) -> list[ProfileEntry]:
    return profile_entries_of_spec(await spec_of_run_in(session, run, org_id))


async def tools_of_selection(  # noqa: PLR0913 - one selection: what, where, who, keyword-only options
    session: AsyncSession,
    selection: Selection,
    project: Project,
    *,
    profiles: Sequence[ProfileEntry] = (),
    report: ProfileReport | None = None,
    bound: frozenset[str] = frozenset(),
    left_out: dict[str, str] | None = None,
    person: frozenset[str] | None = None,
    service_decides: bool = False,
    for_an_interface: bool = False,
    organisational: bool = False,
) -> dict[str, BrokerTool]:
    """What a selection reaches in a project: the run's, or a session's agent's (S41-09). `left_out`, when
    given, collects every operation of a named connector that is NOT offered, with why (S90-18): the same
    filter decides both, so what `/access` says is left out is what the run is not offered. A profile entry
    resolves to the instances that implement it, then goes through the same path as a named connector
    (ADR 0224 §4); `report` collects what it left out. `bound` names the connectors an assistant
    installation's need is bound to (ADR 0133, S63-89): the binding is what reaches them from its
    discussions, so their `selected_projects` availability is not read against the person's personal
    space; the organisation's operation policy, the project's narrowing and the operation's groups are.
    `person` is the groups the person behind the run or the discussion carries (`connector_persons`): a
    connector with `user_groups` is offered only when one matches, and `None`, nobody, matches none of them
    (ADR 0279). `service_decides` (ADR 0282, Ask's connectors only) leaves the rights to the service that
    exposes the connector, which applies the person's own: the organisation's and the project's policy, the
    plugin's approval floor, the operations' groups and the approval conditions no longer filter; an
    undeclared tool and a drifted definition still do (`connectors.held_back`). `for_an_interface` (ADR 0353)
    keeps the tools the server reserves to its own interface, which no model is ever offered.
    A name of the selection is read in the project (`catalogue_rights.connectors_named`, ADR 0393).
    `organisational`, and any `bound` name: the choice was made for the organisation or a person (Ask, an
    assistant, a grant), so it is the organisation's instance of that name, never a reserved one."""
    tools = await _tools_of_connectors(
        session,
        selection,
        project,
        None,
        bound,
        left_out,
        person,
        service_decides,
        for_an_interface,
        report,
        organisational,
    )
    for entry in profiles:
        for name, tool in (await _profile_tools(session, entry, project, report, person)).items():
            tools.setdefault(name, tool)
    return tools


async def _profile_tools(
    session: AsyncSession,
    entry: ProfileEntry,
    project: Project,
    report: ProfileReport | None,
    person: frozenset[str] | None = None,
) -> dict[str, BrokerTool]:
    """The tools one profile entry offers: each instance's operations that are tools of the profile AND that
    the entry lists, then the cap. The instance's policy, groups and approvals apply as for any connector."""
    from ..config import get_settings
    from .plugin_files import profile_tools

    note = report if report is not None else ProfileReport()
    profile = await profile_tools(session, project.org_id, entry.profile)
    if profile is None:
        note.unbound[entry.profile] = (
            "the plugin that declares it is not installed, or declares no such profile"
        )
        return {}
    instances = await implementers_in(session, project, entry.profile)
    if not instances:
        note.unbound[entry.profile] = "no connector of the organisation implements it"
        return {}
    found = await _tools_of_connectors(
        session,
        {name: list(entry.grants) for name in instances},
        project,
        set(profile),
        person=person,
        report=note,
    )
    if not found:
        note.unbound[entry.profile] = "no instance is usable by this project with the tools the entry lists"
        return {}
    # The profile's order, then the instance's name: the same run offers the same tools.
    order = {tool: i for i, tool in enumerate(profile)}
    ranked = sorted(found.values(), key=lambda t: (order[t.operation.name], t.asked))
    cap = get_settings().broker_profile_tool_cap
    if len(ranked) > cap:
        note.left_out[entry.profile] = [t.name for t in ranked[cap:]]
        ranked = ranked[:cap]
    return {t.name: t for t in ranked}


async def implementers_in(session: AsyncSession, project: Project, profile: str) -> list[str]:
    """What `project` calls each instance that implements `profile` (`profile_implementers`, ADR 0393)."""
    rows = await session.execute(select(OrgConnector).where(OrgConnector.org_id == project.org_id))
    return profile_implementers(rows.scalars(), project.id).get(profile, [])


async def _selected_connectors(
    session: AsyncSession, project: Project, names: list[str], organisational: bool
) -> dict[str, OrgConnector]:
    """The instance each name of a selection means (`tools_of_selection`)."""
    if not organisational:
        return dict(await connectors_named(session, project, names))
    rows = await session.execute(
        select(OrgConnector).where(
            OrgConnector.org_id == project.org_id, OrgConnector.name.in_(names), not_reserved()
        )
    )
    return {c.name: c for c in rows.scalars()}


async def _operations_asked(
    session: AsyncSession, project: Project, names: list[str], organisational: bool
) -> list[tuple[ConnectorOperation, OrgConnector, str]]:
    """Every operation of the instance each name of a selection means, with that name. An instance reserved
    to another project is left out here, first: neither a binding nor `all_projects` opens it."""
    meant = await _selected_connectors(session, project, names, organisational)
    asked_by: dict[str, list[str]] = {}
    for asked, instance in meant.items():
        if serves(instance, project):
            asked_by.setdefault(instance.id, []).append(asked)
    found = (
        await session.execute(
            select(ConnectorOperation, OrgConnector)
            .join(OrgConnector, OrgConnector.id == ConnectorOperation.connector_id)
            .where(OrgConnector.id.in_(list(asked_by)))
        )
    ).all()
    return [(operation, instance, asked) for operation, instance in found for asked in asked_by[instance.id]]


async def _tools_of_connectors(  # noqa: PLR0913 - one selection, as `tools_of_selection`
    session: AsyncSession,
    selection: Selection,
    project: Project,
    only: set[str] | None,
    bound: frozenset[str] = frozenset(),
    left_out: dict[str, str] | None = None,
    person: frozenset[str] | None = None,
    service_decides: bool = False,
    for_an_interface: bool = False,
    report: ProfileReport | None = None,
    organisational: bool = False,
) -> dict[str, BrokerTool]:
    """The tools of named connectors; `only` keeps the operations of that set (a profile's tools); a
    connector of `bound` is reached whatever its availability (`tools_of_selection`). `left_out` collects
    why each operation of a named connector is not offered; `report.held`, those a changed definition alone
    keeps from a selection that names them."""
    if not selection:
        return {}
    skipped = left_out if left_out is not None else {}
    groups = {str(g) for g in ((project.config or {}).get("groups") or [])}
    rows = await _operations_asked(session, project, list(selection), organisational or bool(bound))
    narrowing = {
        p.operation_id: p
        for p in (
            await session.execute(
                select(ProjectOperationPolicy).where(ProjectOperationPolicy.project_id == project.id)
            )
        ).scalars()
    }
    tightened = {operation_id: p.policy for operation_id, p in narrowing.items()}
    enabled = await enabled_ids(session, project)
    tools: dict[str, BrokerTool] = {}
    for operation, connector, asked in rows:
        if only is not None and operation.name not in only:
            continue
        name = f"{asked}{SEPARATOR}{operation.name}"
        # ADR 0279: a connector with `user_groups` is for the members of those groups only; `/access` says so
        # once for the connector (`agent_reach._restricted_connectors`), not per operation.
        if not may_use(connector.user_groups, person):
            continue
        if not for_an_interface and not for_the_model(operation.interface):
            skipped[name] = "the server reserves it to its own interface"
            continue
        # ADR 0074: an organisation connector restricted to selected projects reaches only those.
        if connector.availability == SELECTED_PROJECTS and connector.id not in enabled and asked not in bound:
            skipped[name] = "the connector is not enabled for this project"
            continue
        if service_decides:
            if (held := held_back(connector, operation)) is not None:
                skipped[name] = (
                    NOT_DECLARED
                    if held == "undeclared"
                    else "closed by a drift of its definition: a person reviews it and reopens it"
                )
                continue
            effective = "allowed"
        else:
            # A run's tool is no transition's action: `after_person` asks a person (ADR 0391 point 7).
            effective = outside_a_transition(
                human_floor(
                    connector, operation.name, stricter(operation.policy, tightened.get(operation.id))
                )
            )
        effective = personal_floor(project, connector, operation.name, effective)
        if effective == "forbidden":
            skipped[name] = _why_forbidden(operation, tightened.get(operation.id))
            grants = selection[asked]
            _note_a_held_one(report, name, connector, operation, tightened.get(operation.id), groups, grants)
            continue
        if not service_decides and operation.groups and not groups & set(operation.groups):
            skipped[name] = f"reserved to the project groups {', '.join(sorted(operation.groups))}"
            continue
        grants = [g for g in selection.get(asked, []) if fnmatchcase(operation.name, _pattern(g))]
        if not grants:
            skipped[name] = "the version does not name it"
            continue
        # The grants that bind arguments ALL bind (a plain pattern that also matches does not lift
        # them), then the organisation's rule, then the project's: the call must pass each (S60-06).
        constraints = [
            ArgumentConstraint("agent", interpolate(g["arguments"], project.slug))
            for g in grants
            if isinstance(g, dict) and g.get("arguments")
        ]
        if operation.arguments:
            constraints.append(
                ArgumentConstraint("organisation", interpolate(operation.arguments, project.slug))
            )
        project_rule = narrowing.get(operation.id)
        if project_rule is not None and project_rule.arguments:
            constraints.append(
                ArgumentConstraint("project", interpolate(project_rule.arguments, project.slug))
            )
        tools[name] = BrokerTool(
            name,
            connector,
            operation,
            needs_approval=effective == "approval",
            constraints=tuple(constraints),
            conditions=()
            if service_decides
            else tuple(_conditions(connector, operation, project_rule, grants, project.slug)),
            asked=asked,
        )
    if left_out is not None:
        _named_but_absent(selection, rows, left_out)
    return tools


#: Why a named tool has no operation behind it (S90-18).
NOT_DECLARED = "its plugin does not declare it, or discovery has not found it"


def _named_but_absent(selection: Selection, rows: Sequence[Any], left_out: dict[str, str]) -> None:
    """What the version names that no operation answers (S90-18): a connector the organisation does not
    have, or a tool its server does not declare (or has not been discovered)."""
    present = {asked for _, _, asked in rows}
    for connector_name, grants in selection.items():
        names = [operation.name for operation, _, asked in rows if asked == connector_name]
        for grant in grants:
            pattern = _pattern(grant)
            if any(fnmatchcase(name, pattern) for name in names):
                continue
            left_out[f"{connector_name}{SEPARATOR}{pattern}"] = (
                f"the organisation has no connector `{connector_name}`"
                if connector_name not in present
                else f"`{connector_name}` has no such operation: {NOT_DECLARED}"
            )


def _note_a_held_one(
    report: ProfileReport | None,
    name: str,
    connector: OrgConnector,
    operation: ConnectorOperation,
    project_policy: str | None,
    groups: set[str],
    grants: list[Any],
) -> None:
    """Note in `report.held` a closed operation that would be offered but for its changed definition: the
    selection names it, and neither the project's rule nor the operation's groups close it."""
    if (
        report is not None
        and held_back(connector, operation) == "drift"
        and project_policy != "forbidden"
        and (not operation.groups or bool(groups & set(operation.groups)))
        and any(fnmatchcase(operation.name, _pattern(grant)) for grant in grants)
    ):
        report.held[name] = (connector.type, operation.name)


def _why_forbidden(operation: ConnectorOperation, project_policy: str | None) -> str:
    """Why an operation is closed, for `/access` (S90-18): a drift a person has not reviewed, the
    organisation's rule, or the project's."""
    if operation.policy == "forbidden":
        if getattr(operation, "pending_definition", None) is not None:
            return "closed by a drift of its definition: a person reviews it and reopens it"
        return "forbidden by the organisation"
    return "forbidden by the project" if project_policy == "forbidden" else "forbidden"


def _conditions(
    connector: OrgConnector,
    operation: ConnectorOperation,
    project_rule: ProjectOperationPolicy | None,
    grants: list[Any],
    slug: str,
) -> list[ApprovalCondition]:
    """Every level's `approval_when` for one operation (ADR 0250 §3), each with `{project}` replaced: the
    plugin's or the type's floor, the organisation's rule, the project's, then each agent grant's."""
    declared = declared_operation(connector, operation.name)
    written: list[tuple[Literal["plugin", "organisation", "project", "agent"], Any]] = [
        ("plugin", declared.approval_when if declared is not None else None),
        ("organisation", operation.approval_when),
        ("project", project_rule.approval_when if project_rule is not None else None),
        *(("agent", g.get("approval_when")) for g in grants if isinstance(g, dict)),
    ]
    return [ApprovalCondition(level, interpolate(schema, slug)) for level, schema in written if schema]


async def propose_call(
    session: AsyncSession,
    run: Run,
    project: Project,
    tool: BrokerTool,
    arguments: dict[str, Any],
    *,
    reason: str | None = None,
    approval_reason: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    """A tool under approval, called: a governed action, proposed in the name of the run's agent
    (`agent:<slug>`), or of its job step (`job:<actor>`, `proposer_of`). Nothing reaches the server
    before a re-authenticated human approves it — and whoever owns the agent does not approve it
    (separation of roles).

    The same call is the same action, so a call repeated after a person decided answers what became
    of it (ADR 0251 §1, #2535): `202` while it waits or runs, `200` with the effect's result once it
    succeeded, `422` with the person's reason once rejected or with the error once failed, `504` in
    doubt. It never tells a settled action as still pending."""
    from ..errors import ApiError

    arguments = without_confirm(tool, arguments)  # ADR 0290: the platform's, never the model's
    # ADR 0105, ADR 0149 §7: the route is judged BEFORE the action exists, so a refused connector (mode
    # `required`, `off`, no gateway; an outpost that is paused or revoked) leaves no pending action for a
    # person to approve.
    try:
        await route_of(session, tool.connector)
    except RouteRefusal as refused:
        status, body = tool_error(refused)
        named = {name: value for name, value in body.items() if name not in ("error", "type")}
        raise ApiError(
            status, "Network policy", str(refused), type_="network_policy", extra=named
        ) from refused
    # The same call is the same action (#1379, ADR 0035), as for an allowed write: a model retrying or a
    # script run again (ADR 0122) finds its proposal instead of putting a second one before a person.
    from ..db.models import Action

    action_id = call_id(run.id, tool.name, arguments)
    action = await session.get(Action, action_id)
    if action is None:
        action = await _propose_tool_action(
            session, run, project, tool, arguments, action_id, reason=reason, approval_reason=approval_reason
        )
    return await _outcome_of_proposal(session, project, tool, action)


async def _outcome_of_proposal(
    session: AsyncSession, project: Project, tool: BrokerTool, action: Any
) -> tuple[int, dict[str, Any]]:
    """What a call under approval answers, by what became of its action (ADR 0251 §1)."""
    from tranibor_contracts import ActionStatus

    status = action.status
    if status == ActionStatus.IN_DOUBT.value:
        # The same call is the same action, whatever became of it: one that ended in doubt is said
        # so, and repeating the call proposes nothing new (ADR 0149 §5).
        return 504, _in_doubt(project, action)
    if status == ActionStatus.PENDING_APPROVAL.value:
        return 202, _pending(project, action)
    if status == ActionStatus.SUCCEEDED.value:
        # Approved and done: the agent reads what the write returned, masked and capped like a read's
        # (#755), as an allowed write's answer has it.
        result = await _action_result(session, action)
        return 200, bounded_result(result, tool.operation.result_max_bytes)
    if status == ActionStatus.REJECTED.value:
        reason = _rejection_reason(action)
        return 422, {
            "error": f"a person rejected the action: {reason}",
            "code": "action_rejected",
            "action": action.id,
            "status": status,
            "reason": reason,
            "decision_path": f"/p/{project.slug}/actions/{action.id}",
        }
    if status == ActionStatus.FAILED.value:
        return 422, {
            "error": action.error or "the action failed after it was approved",
            "code": "action_failed",
            "action": action.id,
            "status": status,
            "decision_path": f"/p/{project.slug}/actions/{action.id}",
        }
    return 202, {
        "action": action.id,
        "status": status,
        "message": "approved by a person: the write runs as a governed action and is not finished yet; "
        "its result will be in the action's journal",
        "decision_path": f"/p/{project.slug}/actions/{action.id}",
    }


def _rejection_reason(action: Any) -> str:
    """The reason the person who rejected the action wrote (a rejection must say why, ADR 0035)."""
    for entry in reversed(action.decisions or []):
        if entry.get("decision") == "reject" and str(entry.get("reason") or "").strip():
            return str(entry["reason"]).strip()
    return "no reason recorded"


def approval_spec(tool: BrokerTool, project_slug: str) -> ApprovalSpec:
    """Who approves a call of this tool that needs a person (ADR 0052): the members of the group the
    organisation named for the operation — with at least a contributor's rank on the project —, otherwise
    the project's owners (ADR 0035). `{project}-maintainers` is this project's maintainers (S59-11, as for
    a workflow's people, S59-01): one operation rule of the organisation serves every project, the action
    stores the resolved group. The proposed action and the export (S90-20) both read it here."""
    from tranibor_core.dsl.groups import group_for

    from ..schemas.actions import ApprovalSpec, Approver

    if not tool.operation.approver_group:
        return ApprovalSpec()
    group = group_for(tool.operation.approver_group, project_slug)
    return ApprovalSpec(approvers=[Approver.model_validate({"role": str(Role.CONTRIBUTOR), "group": group})])


async def proposed_by_run(session: AsyncSession, run: Run, action_id: str) -> dict[str, Any] | None:
    """An action this run proposed through a tool, as its agent may read it (ADR 0251 §2): its status, its
    decisions (who decided is a role: `approver`, or `policy` for an action born approved), a rejection's
    reason, and the result or the error once settled. None for any other action: the agent reads only
    what it proposed, so another run's action is indistinguishable from one that does not exist."""
    from ..db.models import Action

    action = await session.get(Action, action_id)
    if action is None or action.run_id != run.id or (action.proposed_by or {}).get("run_id") != run.id:
        return None
    decisions = [
        {
            "decision": str(entry.get("decision") or ""),
            "by": "policy" if entry.get("by") == "policy" else "approver",
            "at": entry.get("at"),
            "reason": (str(entry.get("reason") or "").strip() or None),
        }
        for entry in action.decisions or []
    ]
    seen: dict[str, Any] = {
        "action": action.id,
        "status": action.status,
        "title": action.title,
        "decisions": decisions,
        "reason": _rejection_reason(action) if action.status == "rejected" else None,
        "result": None,
        "error": None,
    }
    if action.status == "succeeded":
        seen["result"] = bounded_result(await _action_result(session, action))
    elif action.status in ("failed", "in_doubt"):
        seen["error"] = action.error or (IN_DOUBT_MESSAGE if action.status == "in_doubt" else None)
    return seen


def _action_title(tool: Any) -> str:
    """The title of the action a governed tool call proposes: the tool's description, which an MCP server
    writes for a model and can run to several paragraphs, cut to what an action's title may hold (300).
    The connector's name closes it, so a person still reads where the action goes."""
    suffix = f" ({tool.connector.name})"
    head = " ".join(str(tool.operation.description or tool.operation.name).split())
    room = 300 - len(suffix)
    if len(head) > room:
        head = head[: room - 1].rstrip() + "\u2026"
    return head + suffix


async def _propose_tool_action(  # noqa: PLR0913 - a call is these facts, keyword-only past the action id
    session: AsyncSession,
    run: Run,
    project: Project,
    tool: BrokerTool,
    arguments: dict[str, Any],
    action_id: str | None = None,
    *,
    reason: str | None = None,
    approval_reason: dict[str, str] | None = None,
    decided_by: Decider = "approvers",
) -> Any:
    """A tool call's action: a `connector.call` effect, in the name of the run's proposer (`proposer_of`).
    `reason` says why a person is asked when the operation's own policy would not ask one (ADR 0253 §1);
    `approval_reason`, the condition that matched this call (ADR 0250 §5)."""
    proposed_by, justification = proposer_of(run)
    if reason:
        justification = f"{justification}; {reason}"
    if approval_reason:
        justification = f"{justification}; {condition_said(approval_reason)}"
    return await tool_action(
        session,
        project,
        tool,
        arguments,
        action_id=action_id,
        proposed_by=proposed_by,
        justification=justification,
        run_id=run.id,
        work_item_id=run.work_item_id,
        approval_reason=approval_reason,
        decided_by=decided_by,
    )


def condition_said(why: dict[str, str]) -> str:
    """Why a person decides this call, in words (ADR 0250 §5): the level whose condition matched, and
    where."""
    return f"a person approves it because the {why['level']}'s approval condition matched at {why['path']}"


async def tool_action(  # noqa: PLR0913 - one action: what, by whom, why, keyword-only
    session: AsyncSession,
    project: Project,
    tool: BrokerTool,
    arguments: dict[str, Any],
    *,
    action_id: str | None,
    proposed_by: dict[str, Any],
    justification: str,
    run_id: str | None = None,
    work_item_id: str | None = None,
    approval_reason: dict[str, str] | None = None,
    decided_by: Decider = "approvers",
) -> Any:
    """A governed action of one `connector.call` effect (ADR 0035), proposed by `proposed_by`: a run's
    (`proposer_of`) or an assistant's conversation (S63-10, `conversation_actions`). `approval_reason`: the
    condition that sent this call to a person, which the action records (`approval.reason`, ADR 0250 §5)."""
    from tranibor_contracts import ActionOrigin

    from ..rbac import SYSTEM
    from ..schemas.actions import ActionCreate, ActionEffectSpec
    from .actions import propose

    effect: dict[str, Any] = {
        "effect": "connector.call",
        "with": {
            "connector": tool.connector.name,
            "operation": tool.operation.name,
            "arguments": arguments,
        },
    }
    # What undoes it, as its type declares it (ADR 0052): a firewall rule changed by an action that
    # fails later is put back as it was.
    declared = declared_operation(tool.connector, tool.operation.name)
    if declared is not None and declared.compensation:
        effect["compensate"] = {
            "effect": "connector.call",
            "with": {"connector": tool.connector.name, **declared.compensation},
        }
    approval = approval_spec(tool, project.slug)
    body = ActionCreate(
        # The workflow's own name for it, the same for every customer (ADR 0393); the effect above keeps the
        # instance's, and `propose` adds its id: that instance and no other.
        kind=f"{tool.asked or tool.connector.name}.{tool.operation.name}",
        title=_action_title(tool),
        justification=justification,
        params={"arguments": arguments},
        effects=[ActionEffectSpec.model_validate(effect)],
        approval=approval,
        work_item_id=work_item_id,
    )
    action = await propose(
        session,
        project,
        body,
        origin=ActionOrigin.TOOL.value,
        proposed_by=proposed_by,
        principal=SYSTEM,
        run_id=run_id,
        action_id=action_id,
        decided_by=decided_by,
        instance=tool.connector.id,
        as_written=True,
    )
    if approval_reason:
        action.approval = {**(action.approval or {}), "reason": dict(approval_reason)}
    return action


def proposer_of(run: Run) -> tuple[dict[str, Any], str]:
    """Who proposes a run's tool action, and the justification that says it (#1364).

    A run of a registry agent proposes as that agent (`agent:<slug>`), whose owner does not decide.
    A job step (ADR 0056) has no registry agent: it proposes as the workflow actor that runs it
    (`job:<actor>`), the name the workflow gives the step. No person owns a job — its command and
    its `tools:` are the workflow's, reviewed with it, like a transition's action (`kind: system`) —
    so the separation of roles excludes nobody (`services/actions.py::_agent_owner`).
    """
    if is_job_step(run):
        name = run.actor or run.transition_id or "job"
        return (
            {"kind": "job", "id": f"job:{name}", "run_id": run.id},
            f"proposed by the job step {name} in run {run.id}",
        )
    return (
        {"kind": "agent", "id": f"agent:{run.agent_slug}", "run_id": run.id},
        f"proposed by the agent {run.agent_slug} in run {run.id}",
    )


def call_id(run_id: str, tool: str, arguments: dict[str, Any]) -> str:
    """The same call (run, tool, arguments) is the same action: replayed, it redoes nothing."""
    canonical = json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)
    return str(uuid.uuid5(_CALL_NAMESPACE, f"{run_id}:{tool}:{canonical}"))


async def write_through_action(
    session: AsyncSession, run: Run, project: Project, tool: BrokerTool, arguments: dict[str, Any]
) -> tuple[int, dict[str, Any], bool]:
    """An ALLOWED write, called by a run (#241, amends ADR 0034): a governed action, approved by the
    policy — journaled under its key, done once, compensated if a later step fails — and played by
    the `ActionWorkflow`, never by the request. The broker waits for its outcome, bounded
    (`courtier_attente_ecriture_s`), to hand the agent what the server answered; beyond that, 202
    and the action's id. The same call replayed returns the same action.

    Returns (code, body, created) — `created`: this call created the action (the price is counted once).
    """
    arguments = without_confirm(tool, arguments)  # ADR 0290: the platform's, never the model's
    # ADR 0105: the route is judged BEFORE the action exists. Refused here, nothing is created, the
    # price is 0 (`created` is False) and the ledger skips a `network_policy` result; judged only in the
    # workers, an action and a priced line would already exist.
    try:
        await route_of(session, tool.connector)
    except RouteRefusal as refused:
        return (*tool_error(refused), False)
    from tranibor_contracts import ActionStatus

    from ..config import get_settings
    from ..db.models import Action
    from ..db.session import ALL_ORGS, release_connection, session_scope
    from ..temporal import action_id as temporal_action_id
    from ..temporal import get_temporal
    from .actions import action_policy, approved_by_policy

    action_id = call_id(run.id, tool.name, arguments)
    action = await session.get(Action, action_id)
    created = action is None
    if action is None:
        action = await _propose_tool_action(
            session, run, project, tool, arguments, action_id, decided_by="policy"
        )
        worst, _reasons = await action_policy(session, project, action.effects, action.params or {})
        if worst != "allowed":
            # Tightened since the announcement (the organisation, the project): a person decides.
            return 202, _pending(project, action), created
        await approved_by_policy(session, project, action)
        # The row must be VISIBLE before the workflow reads it, and the wait below reads what the
        # worker commits: we commit here, whoever called. The run token's scope only lives for one
        # transaction: the session's next one sets it again, and until then it holds no connection —
        # neither while Temporal is asked nor while the wait below polls (#1354).
        await release_connection(session)
        with organisation_scope(project.org_id):
            await get_temporal().start_action(temporal_action_id(action.id), {"action_id": action.id})
    deadline = time.monotonic() + get_settings().courtier_attente_ecriture_s
    in_doubt = ActionStatus.IN_DOUBT.value
    finished = {
        ActionStatus.SUCCEEDED.value,
        ActionStatus.FAILED.value,
        ActionStatus.REJECTED.value,
        in_doubt,
    }
    # A call that found its action already there read it in the request's transaction: that one ends
    # before the wait too.
    async with outside_the_transaction(session):
        while True:
            # One SHORT read per round, on a connection of its own given back at once: a transaction
            # held open between two rounds would keep, under SQLite, the lock that stops the worker
            # from committing what it writes — the wait would bound itself —, and on PostgreSQL a
            # connection idle in transaction.
            async with session_scope(orgs=ALL_ORGS) as reading:
                current = await reading.get(Action, action_id)
                status = current.status if current is not None else action.status
            if status in finished or time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.2)
    await session.refresh(action)
    if action.status == ActionStatus.SUCCEEDED.value:
        # The write is done: its result is masked and capped like a read's (#755), never refused —
        # a 422 would tell the agent that an effect that happened did not.
        result = await _action_result(session, action)
        return 200, bounded_result(result, tool.operation.result_max_bytes), created
    if action.status == in_doubt:
        # Sent, and nobody knows whether it was executed: a claim that got no answer (504), booked
        # like any call that may have reached its server. The agent that repeats the call finds this
        # action again and is told the same: nothing replays it.
        return 504, _in_doubt(project, action), created
    if action.status in finished:
        refusal = {"error": action.error or f"action {action.status}", "action": action.id}
        return 422, refusal, created
    if action.status == ActionStatus.PENDING_APPROVAL.value:
        return 202, _pending(project, action), created
    return (
        202,
        {
            "action": action.id,
            "status": action.status,
            "message": "the write runs as a governed action and is not finished yet: its result will be "
            "in the action's journal",
            "decision_path": f"/p/{project.slug}/actions/{action.id}",
        },
        created,
    )


def _pending(project: Project, action: Any) -> dict[str, Any]:
    return {
        "action": action.id,
        "status": action.status,
        "message": "proposed: a person approves it in the console before anything is done",
        "decision_path": f"/p/{project.slug}/actions/{action.id}",
    }


#: What an agent is told of an action one of whose effects was sent and never answered (ADR 0149 §5),
#: the first time and every time it repeats the call.
IN_DOUBT_MESSAGE = (
    "the write was sent and its answer never came: nobody knows whether it was executed. It is not "
    "replayed and nothing was undone; repeating the call returns this same action. A person checks "
    "the system the write was for"
)


def _in_doubt(project: Project, action: Any) -> dict[str, Any]:
    return {
        "error": action.error or IN_DOUBT_MESSAGE,
        "code": "action_in_doubt",
        "action": action.id,
        "status": action.status,
        "message": IN_DOUBT_MESSAGE,
        "decision_path": f"/p/{project.slug}/actions/{action.id}",
    }


async def _action_result(session: AsyncSession, action: Any) -> dict[str, Any]:
    """What the write returned, in the format of an MCP result: the agent reads the same as from a
    direct call — plus the id of the action that made it."""
    from ..db.models import ActionEffect

    effect = (
        await session.execute(
            select(ActionEffect).where(ActionEffect.action_id == action.id, ActionEffect.position == 0)
        )
    ).scalar_one_or_none()
    returned: dict[str, Any] = dict(effect.result or {}) if effect is not None else {}
    if isinstance(returned.get("content"), list):
        return {**returned, "action": action.id}
    text = {"type": "text", "text": _json(returned)}
    return {"content": [text], "structuredContent": returned, "action": action.id}


class ArgumentsRefused(ValueError):  # noqa: N818 - a refusal with a reason, answered as a 400
    pass


class ArgumentsOutsideGrant(ArgumentsRefused):
    """The arguments satisfy the operation's schema but leave what a level grants (S60-06): answered as
    the problem `arguments_outside_grant`, naming the level and the JSON path."""

    code = "arguments_outside_grant"

    def __init__(self, tool: str, level: str, path: str, message: str) -> None:
        super().__init__(f"arguments outside the {level} grant of {tool} at {path}: {message}")
        self.level = level
        self.path = path


def refuse_a_file(tool: BrokerTool, arguments: dict[str, Any]) -> None:
    """A file of a work item is attached by a workflow's action, which a person approves (ADR 0395 point 5):
    an agent that calls such an operation itself gives nothing under that argument."""
    from ..effects import EffectRefused
    from .action_outputs import file_arguments

    try:
        declared = file_arguments(tool.operation.input_schema)
    except EffectRefused as refused:
        raise ArgumentsRefused(f"{tool.name}: {refused}") from refused
    if given := sorted(set(declared) & set(arguments)):
        raise ArgumentsRefused(
            f"`{given[0]}` of {tool.name} takes a file of a work item: an agent cannot attach one in this "
            "version, a workflow's action does"
        )


def check_arguments(tool: BrokerTool, arguments: dict[str, Any]) -> None:
    """The announced schema is applied BEFORE the call: a paying provider does not receive a
    malformed call, and the registry does not count it. Then each level's constraint (S60-06): a call
    the schema accepts may still leave what the agent, the organisation or the project grants. The connector's
    confirm argument is the platform's (ADR 0290): checked as the platform will send it, false."""
    refuse_a_file(tool, arguments)
    confirms = two_step_argument(tool)
    if confirms is not None:
        arguments = {**arguments, confirms: False}
    if tool.operation.input_schema:
        import jsonschema

        try:
            jsonschema.validate(arguments, tool.operation.input_schema)
        except jsonschema.ValidationError as exc:
            path = "/".join(str(p) for p in exc.absolute_path) or "(root)"
            raise ArgumentsRefused(
                f"argument refused by the schema of {tool.name} at {path}: {exc.message}"
            ) from exc
    for constraint in tool.constraints:
        found = violation(constraint.schema, arguments)
        if found is not None:
            raise ArgumentsOutsideGrant(tool.name, constraint.level, *found)


async def call(
    session: AsyncSession,
    tool: BrokerTool,
    arguments: dict[str, Any],
    *,
    run: Run | None = None,
    project: Project | None = None,
    acting: Acting | None = None,
    whole: bool = False,
) -> tuple[int, dict[str, Any]]:
    """`tools/call` on the server, with the connector's key resolved HERE, never in the pod.

    `acting` (ADR 0135): `None` or `service` is the connector's own identity, as ever; `user_exchange`
    calls it with a token exchanged for the person, and fails with `identity_unavailable` (422, no
    call made) when that token cannot be had — never under the connector's identity.

    Two halves of one network policy hold it (ADR 0070, amended): the organisation's network bounds
    are read FIRST, so a host its ceiling refuses (403) or that the organisation already called too
    often this minute (429) never receives the call; then every request runs under the
    organisation's egress allowlist (S39-22, ADR 0066), so a host it has not opened is a tool error
    that says so, not a timeout.

    `whole`: the platform reads the answer itself, never a model (a mailbox's messages, S112-63): neither
    masked nor cut, and whoever asks bounds and masks what it keeps."""
    from ..call_durations import connector_call
    from .egress import egress_scope_for_org

    connector = tool.connector
    origin = "run" if run is not None else "platform" if whole else "ask"
    with connector_call(connector.name, tool.operation.name, origin) as outcome:
        async with egress_scope_for_org(session, connector.org_id, "api", f"mcp:{connector.name}"):
            code, body = await _call(
                session, tool, arguments, run=run, project=project, acting=acting, whole=whole
            )
        outcome.answered(code, body)
    return code, body


#: The names of the member secrets the last call of this task sent (ADR 0278): never a value. The booking of
#: the call reads it (`member_audit`) so that its event names what left; `_call` resets it at its start.
_MEMBER_FIELDS_SENT: ContextVar[tuple[str, ...]] = ContextVar("member_fields_sent", default=())


#: Who the last call of this task went out as (S102-08, ADR 0334 §9): `person` (a person's mode),
#: `member_secret` (the connector's identity, carrying the member's own secret), `connector` (the connector's
#: own identity) or None when no call left. `_call` resets it at its start; `identity_used` reads it.
_IDENTITY_USED: ContextVar[str | None] = ContextVar("identity_used", default=None)


def identity_used() -> str | None:
    """Who the call this task just made went out as, never a name: what a recipe's run page says of it."""
    return _IDENTITY_USED.get()


def forget_identity() -> None:
    """Before a call that may stop before it leaves: nothing went out yet."""
    _IDENTITY_USED.set(None)


def member_audit() -> dict[str, Any]:
    """`{"member_secrets": [field, ...]}` for the call this task just made, or nothing: the audit keeps the
    NAMES of the member's own secrets the server received, never what they were (ADR 0278 §6)."""
    sent = _MEMBER_FIELDS_SENT.get()
    return {"member_secrets": list(sent)} if sent else {}


async def _person_behind(
    session: AsyncSession, instance: Any, run: Run | None, acting: Acting | None
) -> str | None:
    """The member a call is made for, whose own secrets the server may receive (ADR 0278 §5), or None: the
    person of a `user_exchange` or `user_consent` call, the person of a conversation, the person a run's
    `person:`/`mcp:` initiator names. A schedule, a trigger, a machine or a delegated start has none."""
    if acting is not None:
        if acting.mode in (USER_EXCHANGE, USER_CONSENT) and acting.user_id:
            return acting.user_id
        if acting.person:
            return acting.person
    if run is not None:
        return await member_secrets.person_of_initiator(session, run.initiated_by, instance.org_id)
    return None


async def _refuse_without_the_member_token(
    session: AsyncSession, instance: OrgConnector, person: str | None, sent: list[str]
) -> None:
    """A server that answers no call without the member's own token (`required` member fields, ADR 0334 §10)
    is never called without it: nobody behind the call is `identity_unavailable`, a person who has not given
    it is `member_secret_missing` with the page where they type it. Nothing leaves in either case."""
    if not member_secrets.identifies_the_person(instance):
        return
    if person is None:
        raise IdentityUnavailable(
            f"`{instance.name}` answers only with a member's own token, and nobody stands behind this call"
        )
    org = await session.get(Organization, instance.org_id)
    await member_secrets.refuse_missing(instance, sent, org.slug if org is not None else "")


#: The last call's result, whole, for its server's interface (ADR 0353): its secrets masked, never cut,
#: `None` when the connector shows none. `_call` resets it at its start; `result_for_the_interface` reads it.
_WHOLE_RESULT: ContextVar[dict[str, Any] | None] = ContextVar("whole_result", default=None)


def result_for_the_interface() -> dict[str, Any] | None:
    """What the last call of this task answered, for the interface its server shows of it: the model reads a
    bounded text, an interface needs the object. `None` when the connector's interfaces are not turned on."""
    return _WHOLE_RESULT.get()


async def _client_for(
    session: AsyncSession,
    tool: BrokerTool,
    via_gateway: bool,
    run: Run | None,
    project: Project | None,
    acting: Acting | None,
) -> Any:
    """The client of one call (see `_client_of`)."""
    return await _client_of(session, tool.connector, tool.operation.name, via_gateway, run, project, acting)


async def _client_of(
    session: AsyncSession,
    instance: OrgConnector,
    operation: str,
    via_gateway: bool,
    run: Run | None,
    project: Project | None,
    acting: Acting | None,
) -> Any:
    """The client of one call, or of one listing (`list_as`). A person's mode (ADR 0135) never goes through a
    gateway and never falls back to the connector's own identity: its token is one call's, exchanged or drawn
    here and handed to this client only."""
    mode = acting.mode if acting is not None else None
    # What the person types for this server (ADR 0278): for a plugin's server only, which never goes through
    # a gateway or an outpost; `_person_behind` is None for a call nobody asked for.
    person = await _person_behind(session, instance, run, acting)
    member_headers, sent = await member_secrets.headers_for(session, instance, person)
    _MEMBER_FIELDS_SENT.set(tuple(sent))
    await _refuse_without_the_member_token(session, instance, person, sent)
    _IDENTITY_USED.set(
        "person"
        if acting is not None and mode in (USER_EXCHANGE, USER_CONSENT)
        else ("member_secret" if sent else "connector")
    )
    if acting is not None and mode in (USER_EXCHANGE, USER_CONSENT):
        if via_gateway:
            raise IdentityUnavailable(f"the `{mode}` identity does not go through an MCP gateway")
        from .plugin_servers import connector_client as direct_client

        if mode == USER_EXCHANGE:
            try:
                bearer = await exchanged_token(session, instance, acting)
            except SignInAgain as again:
                if acting.refresh_secret:
                    raise  # a delegation's offline token is the delegator's: no link for the caller
                # ADR 0277: the person's own sign-in token is gone; signing in again reseals it.
                org = await session.get(Organization, instance.org_id)
                url = connect_url(org.slug if org is not None else "", instance.name)
                raise AccountNotConnected(
                    instance.name,
                    f"your sign-in no longer reaches `{instance.name}`: open {url} to sign in again, "
                    "then ask again. Continue without this source until then.",
                    url,
                ) from again
            return await direct_client(session, instance, bearer=bearer, member_headers=member_headers)
        token = await consented_token(session, instance, acting.user_id, acting.org_id)
        return await direct_client(session, instance, user_token=token, member_headers=member_headers)
    return await connector_client(
        session,
        instance,
        lambda: identity_of_run(session, run, project, instance, operation),
        member_headers=member_headers,
    )


async def client_as(session: AsyncSession, instance: Any, operation: str, acting: Acting) -> Any:
    """The client a governed effect calls `instance` with as the person `acting` names (a recipe's write its
    owner confirmed, ADR 0334 §4): the person's exchanged or consented token, their member secrets, never a
    gateway and never the connector's own identity. `IdentityUnavailable` or `AccountNotConnected` when the
    person cannot be called as."""
    route = await route_of(session, instance)
    return await _client_of(session, instance, operation, route.via_gateway, None, None, acting)


async def begin_list_as(
    session: AsyncSession, connector: OrgConnector, acting: Acting, *, timeout_s: float | None = None
) -> asyncio.Task[list[str]]:
    """Starts the `tools/list` of `connector` as the person `acting` names, and returns the task that ends
    with the names the server lists for them (S63-130, ADR 0285).

    It takes the same steps as a call, in the same order: the route (ADR 0105, ADR 0149), the organisation's
    network bounds (ADR 0070), the person's token (ADR 0135, never the connector's own identity) and the
    organisation's egress allowlist. Those steps use `session`, so they run here, one after another; the
    request itself runs in the task, which holds no session and captured the egress scope, so a caller may
    start several and await them together. The route's refusals, an unavailable identity and a missing
    account are raised here, before anything is sent; a failure of the server is the task's.

    `timeout_s` bounds the whole listing (`initialize`, the pages): the task then ends with `TimeoutError`."""
    from .egress import egress_scope_for_org

    if acting.mode not in (USER_EXCHANGE, USER_CONSENT):
        raise IdentityUnavailable(
            "a listing as a person needs the `user_exchange` or `user_consent` identity"
        )
    async with egress_scope_for_org(session, connector.org_id, "api", f"mcp:{connector.name}"):
        route = await route_of(session, connector)
        try:
            await enforce_connector_call(session, connector, polite=not route.via_gateway, host=route.host)
        except (PlatformNetworkRefused, PlatformRateLimited) as refused:
            raise IdentityUnavailable(str(refused)) from refused
        client = await _client_of(session, connector, "tools/list", route.via_gateway, None, None, acting)
        if not hasattr(client, "list_tools"):
            raise IdentityUnavailable(f"`{connector.name}` is not an MCP server")

        async def listing() -> list[str]:
            tools = client.list_tools()
            found = await (asyncio.wait_for(tools, timeout_s) if timeout_s else tools)
            return [str(tool.name) for tool in found]

        # The task copies the context here: the egress scope of this block governs its requests.
        return asyncio.create_task(listing())


async def list_as(
    session: AsyncSession, connector: OrgConnector, acting: Acting, *, timeout_s: float | None = None
) -> list[str]:
    """The names `connector`'s server lists for the person `acting` names (see `begin_list_as`)."""
    return await (await begin_list_as(session, connector, acting, timeout_s=timeout_s))


def trace_id_sent(tool: BrokerTool, run: Run | None) -> str | None:
    """The trace id a call of `tool` for `run` carries to its connector (ADR 0169 §6), or None.

    None when no run makes the call, or when the connector is not reached by a plain MCP request: a
    connector at an outpost is placed at a rendezvous whose `Call` has no field for it (a contract
    change, not taken here), and a directory has no MCP at all. `tool.called` records this value."""
    from .outpost_writes import at_an_outpost

    connector = tool.connector
    if run is None or connector.kind != "mcp" or at_an_outpost(connector):
        return None
    return telemetry.propagated_trace_id(run.id)


async def _call(
    session: AsyncSession,
    tool: BrokerTool,
    arguments: dict[str, Any],
    *,
    run: Run | None = None,
    project: Project | None = None,
    acting: Acting | None = None,
    whole: bool = False,
) -> tuple[int, dict[str, Any]]:
    import httpx
    from tranibor_adapters.errors import AdapterError
    from tranibor_adapters.mcp import McpError, calling_with
    from tranibor_core.redaction import redact
    from tranibor_core.secrets import SecretNotFound

    instance = tool.connector
    _MEMBER_FIELDS_SENT.set(())
    _IDENTITY_USED.set(None)
    _WHOLE_RESULT.set(None)
    try:
        refuse_a_file(tool, arguments)  # whatever door the call came by
    except ArgumentsRefused as refused:
        return 400, {"error": str(refused), "type": "invalid_arguments"}
    # ADR 0105, ADR 0149: how the connector is reached is decided first; a refusal of the route (the
    # gateway's, an outpost's) leaves nothing behind.
    try:
        route = await route_of(session, instance)
    except RouteRefusal as refused:
        return tool_error(refused)
    try:
        await enforce_connector_call(
            session,
            instance,
            project=project,
            run_id=run.id if run else None,
            agent_slug=run.agent_slug if run else None,
            # The gateway's host is judged like any other; its politeness is the gateway's job (ADR 0105).
            polite=not route.via_gateway,
            host=route.host,
        )
    except PlatformNetworkRefused as refused:
        return 403, {"error": f"{refused.message()}: {WHERE}", "type": "network_policy"}
    except PlatformRateLimited as rate_limited:
        return 429, {"error": str(rate_limited), "type": "rate_limited"}
    try:
        # A gateway connector (ADR 0105) goes through the gateway, signed with this call's identity; a
        # connector at an outpost (ADR 0149), through that outpost's rendezvous; a plugin's server
        # (ADR 0096), its Service and bearer token; any other, its type's adapter.
        client = await _client_for(session, tool, route.via_gateway, run, project, acting)
        # A server may take thirty seconds to answer: the caller's transaction, when it allows it,
        # does not wait for it on a pooled connection (#1354).
        async with outside_the_transaction(session):
            if hasattr(client, "call_tool"):
                # The run's W3C trace context travels with the call, so that it can be found in the
                # remote system's logs (ADR 0169 §6): the trace id, never a secret nor a person.
                carried = (
                    telemetry.propagation_headers(run.id)
                    if run is not None and trace_id_sent(tool, run)
                    else {}
                )
                with calling_with(carried):
                    result = await client.call_tool(tool.operation.name, arguments)
            else:
                # A connector that is not MCP (a directory): its declared operation, by its name,
                # returned in the format of an MCP result — the agent reads the same everywhere.
                raw = await client.execute(tool.operation.name, arguments)
                result = {"content": [{"type": "text", "text": _json(raw)}], "structuredContent": raw}
    except AccountNotConnected as missing:
        return 422, {"error": str(missing), "type": NOT_CONNECTED, "connect_url": missing.connect_url}
    except member_secrets.MemberSecretMissing as no_token:
        # ADR 0334 §10: the person gives their own token in My account; nothing was sent.
        return 422, {"error": str(no_token), "type": member_secrets.MISSING, "connect_url": no_token.url}
    except IdentityUnavailable as unavailable:
        return 422, {"error": str(unavailable), "type": UNAVAILABLE}
    except McpError as mcp_error:
        return 502, {"error": redact(str(mcp_error))}
    except RouteRefusal as refused:
        # A lost assertion key or credential of the gateway; an outpost that is offline, that refused,
        # that did not answer in time, or a call its door did not admit: refused, never a 500.
        return tool_error(refused)
    except AdapterError as adapter_refusal:
        return 422, {"error": redact(str(adapter_refusal))}
    except (SecretNotFound, httpx.HTTPError) as failure:
        return 502, {"error": redact(f"{instance.name} unreachable: {failure}")}
    return _answered(tool, result, run=run, whole=whole)


def _answered(
    tool: BrokerTool, result: dict[str, Any], *, run: Run | None, whole: bool
) -> tuple[int, dict[str, Any]]:
    """What the caller is given of a server's answer."""
    refusal = output_refusal(tool, result)
    if refusal is not None:
        return 422, {"error": refusal, "type": "output_schema"}
    if whole:
        return (200 if not result.get("isError") else 422), result
    # A job (ADR 0056) has no model to protect: a snapshot's seven years of bars are its input, and a
    # cut answer is no bars at all. It is masked, never cut (S40-13b).
    job = run is not None and run.backend == "job"
    if interfaces_on(tool.connector):
        _WHOLE_RESULT.set(_masked(result))
    return (200 if not result.get("isError") else 422), bounded_result(
        result, tool.operation.result_max_bytes, cut=not job
    )


#: The marker a capped result ends with: the agent knows it did not read everything.
TRUNCATED = "[truncated by the platform: {returned} of {total} bytes; ask for less]"


def output_refusal(tool: BrokerTool, result: dict[str, Any]) -> str | None:
    """Why a successful result breaks the `outputSchema` its server declared, or None (#755).

    A server that declares one and answers outside it is not answering the operation the
    organisation opened: the agent gets a 422 that names where, not the payload."""
    schema = tool.operation.output_schema
    if not schema or result.get("isError"):
        return None
    import jsonschema

    if "structuredContent" not in result:
        return (
            f"result of {tool.name} refused: its server declares an output schema"
            " and sent no structuredContent"
        )
    try:
        jsonschema.validate(result["structuredContent"], schema)
    except jsonschema.ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path) or "(root)"
        # The rule broken, never `exc.message`: it quotes the value, and the value is the payload.
        rule = f"{exc.validator} {json.dumps(exc.validator_value, default=str)[:200]}"
        return f"result of {tool.name} refused by its output schema at {where}: fails `{rule}`"
    except jsonschema.SchemaError as exc:
        return f"result of {tool.name} refused: its server declares an invalid output schema ({exc.message})"
    return None


def result_limit(declared: int | None = None) -> int:
    """The cap a tool result is held to (S40-17): what its operation or its catalogue entry declares,
    else `broker_result_max_bytes` — and never above `broker_result_ceiling_bytes`."""
    from ..config import get_settings

    settings = get_settings()
    return min(declared or settings.broker_result_max_bytes, settings.broker_result_ceiling_bytes)


def bounded_result(
    result: dict[str, Any], declared: int | None = None, *, cut: bool = True
) -> dict[str, Any]:
    """A tool result as the agent may read it (#755): secrets masked in what it says, and no larger
    than `result_limit(declared)`, its data counted once (#1374): a text block that serializes its
    `structuredContent` — how `_call` wraps a directory's answer, what MCP asks a server to write —
    is not counted again, since an agent reads one or the other (the run's tool server shows the
    model the structure, a script gets the structure); a text that says something else
    (`web_fetch`'s page, a server's summary) is counted with it. A larger one keeps its text, cut,
    with `TRUNCATED` at the end. Its `structuredContent` is dropped when a text block serializes it:
    cutting the text cuts it, and half an object is not the object. When the text says something
    else, the structure is another datum, whole: it stays beside the cut text when both fit the bound
    (`web_fetch`'s page cut, what was fetched kept, #1383). `cut=False` masks only: a job reads the
    answer, not a model (S40-13b)."""
    masked = _masked(result)
    if not cut:
        return masked
    limit = result_limit(declared)
    total = len(_json(data_once(masked)).encode("utf-8"))
    if total <= limit:
        return masked
    kept = {k: v for k, v in masked.items() if k not in ("content", "structuredContent")}
    text = result_text(masked)
    structured = masked.get("structuredContent")
    if structured is not None and not _serialized_in_text(masked, structured):
        beside = _cut(
            text,
            lambda note: {
                **kept,
                "content": [{"type": "text", "text": note}],
                "structuredContent": structured,
            },
            total,
            limit,
        )
        if len(_json(beside).encode("utf-8")) <= limit:
            return beside
    return _cut(text, lambda note: {**kept, "content": [{"type": "text", "text": note}]}, total, limit)


def bounded_payload(payload: Any, declared: int | None = None) -> Any:
    """Any tool answer as the agent may read it (#759): a catalogue tool's JSON, a plugin's body. An
    MCP result goes through `bounded_result`; anything else has its strings masked and, when larger
    than `result_limit(declared)`, becomes `{"text": <its JSON, cut, with TRUNCATED>, "truncated"}`."""
    if isinstance(payload, dict) and isinstance(payload.get("content"), list):
        return bounded_result(payload, declared)
    masked = _masked_strings(payload)
    limit = result_limit(declared)
    total = len(_json(masked).encode("utf-8"))
    if total <= limit:
        return masked
    return _cut(_json(masked), lambda note: {"text": note}, total, limit)


def _cut(text: str, shape: Callable[[str], dict[str, Any]], total: int, limit: int) -> dict[str, Any]:
    """`shape(text cut + TRUNCATED)` with `truncated` beside it, no larger than `limit` as JSON."""
    whole = text.encode("utf-8")
    room = limit
    while True:
        kept = whole[:room].decode("utf-8", errors="ignore")
        returned = len(kept.encode("utf-8"))
        cut = {
            **shape(f"{kept}\n{TRUNCATED.format(returned=returned, total=total)}"),
            "truncated": {"returned_bytes": returned, "total_bytes": total},
        }
        # JSON escapes what it quotes: shrink by what is still over, until it fits.
        over = len(_json(cut).encode("utf-8")) - limit
        if over <= 0 or room == 0:
            return cut
        room = max(0, room - over)


def _masked_strings(value: Any) -> Any:
    """`redact` on every string of a JSON value, keys left as they are."""
    from tranibor_core.redaction import redact

    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_masked_strings(v) for v in value]
    if isinstance(value, dict):
        return {k: _masked_strings(v) for k, v in value.items()}
    return value


def _masked(result: dict[str, Any]) -> dict[str, Any]:
    """`redact` on every text the agent reads: text blocks, embedded text resources, and the strings
    of `structuredContent`. Binary blocks (images, audio) are left as they are: base64 is not prose."""
    from tranibor_core.redaction import redact

    def block(item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        if item.get("type") == "text" and isinstance(item.get("text"), str):
            return {**item, "text": redact(item["text"])}
        resource = item.get("resource")
        if (
            item.get("type") == "resource"
            and isinstance(resource, dict)
            and isinstance(resource.get("text"), str)
        ):
            return {**item, "resource": {**resource, "text": redact(resource["text"])}}
        return item

    masked = dict(result)
    if isinstance(masked.get("content"), list):
        masked["content"] = [block(b) for b in masked["content"]]
    if "structuredContent" in masked:
        masked["structuredContent"] = _masked_strings(masked["structuredContent"])
    return masked


def _json(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, default=str)


def result_text(result: dict[str, Any]) -> str:
    """What the agent will read: the text blocks of an MCP result."""
    blocks = result.get("content") or []
    return "\n".join(
        str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"
    )


def session_text(result: dict[str, Any]) -> str:
    """What a session's model reads of a tool answer (S40-18c): its text blocks, then its
    `structuredContent` as JSON unless a text block already serializes it, as MCP asks a server to
    do. The answer was bounded and masked before (`bounded_result`), its structured part with it."""
    text = result_text(result)
    structured = result.get("structuredContent")
    if structured is None or _serialized_in_text(result, structured):
        return text
    return f"{text}\n{_json(structured)}" if text else _json(structured)


def _serialized_in_text(result: dict[str, Any], structured: Any) -> bool:
    return any(serializes(block, structured) for block in result.get("content") or [])


def readable_text(payload: Any) -> str:
    """What the agent will read of any tool answer: an MCP result's text blocks and every string of
    its `structuredContent` (S40-18b), otherwise every string of the JSON, keys included — a
    catalogue provider or a plugin writes both (S40-18)."""
    if isinstance(payload, dict) and isinstance(payload.get("content"), list):
        structured = payload.get("structuredContent")
        if structured is None:
            return result_text(payload)
        return f"{result_text(payload)}\n{readable_text(structured)}"
    strings: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, str):
            strings.append(value)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, dict):
            for k, v in value.items():
                strings.append(str(k))
                walk(v)

    walk(payload)
    return "\n".join(strings)


#: Why a call that sends data out needs a person once its run read a restricted base (ADR 0253 §1).
EXPORTS_AFTER_RESTRICTED_READ = (
    "a person approves it because the run read restricted content and the operation sends data out "
    "(exports_data)"
)


def effects_of(tool: BrokerTool) -> set[str]:
    """What the operation does beyond `access`: the organisation's classification and the floor its plugin
    or its type declares (ADR 0253 §2)."""
    declared = declared_operation(tool.connector, tool.operation.name)
    return set(tool.operation.effects or []) | set(declared.effects if declared is not None else ())


def two_step_name(connector: OrgConnector, operation: ConnectorOperation) -> str | None:
    """The boolean argument an operation takes to preview while it is false and apply once it is true, when
    the administrator declared it on the connector (`config.confirm_argument`, S63-129, ADR 0284) AND the
    operation's schema has it as a boolean. Never detected from a schema: a `dry_run` or `confirm` flag only
    promises no side effect if the administrator says so."""
    name = (getattr(connector, "config", None) or {}).get("confirm_argument")
    if not isinstance(name, str) or not name:
        return None
    properties = (operation.input_schema or {}).get("properties")
    declared = properties.get(name) if isinstance(properties, dict) else None
    return name if isinstance(declared, dict) and declared.get("type") == "boolean" else None


def two_step_argument(tool: BrokerTool) -> str | None:
    """`two_step_name` of a tool's connector and operation."""
    return two_step_name(tool.connector, tool.operation)


def without_property(schema: dict[str, Any], name: str) -> dict[str, Any]:
    """A schema without one property and its `required` entry (a copy; the input is not touched)."""
    properties = schema.get("properties")
    if not isinstance(properties, dict) or name not in properties:
        return schema
    out = {**schema, "properties": {k: v for k, v in properties.items() if k != name}}
    if isinstance(out.get("required"), list):
        out["required"] = [n for n in out["required"] if n != name]
    return out


def without_confirm(tool: BrokerTool, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments a MODEL sent, without the connector's confirm argument (ADR 0290): it is the platform's,
    so a value the model sends is dropped before the arguments are checked, keyed and stored."""
    name = two_step_argument(tool)
    if name is None or name not in arguments:
        return arguments
    return {k: v for k, v in arguments.items() if k != name}


def confirmed_for_a_read(tool: BrokerTool, arguments: dict[str, Any]) -> dict[str, Any]:
    """A run's READ whose schema declares the confirm argument is called with it false, whatever the model
    sent, so a write the administrator classed as a read can never apply (ADR 0284 §5, ADR 0290)."""
    name = two_step_argument(tool)
    return arguments if name is None else {**arguments, name: False}


async def exports_after_restricted_read(session: AsyncSession, run: Run, tool: BrokerTool) -> bool:
    """Whether this call sends the organisation's data out from a run whose work item read a restricted base
    (ADR 0114): it then needs a person, whatever the operation's policy says (ADR 0253 §1)."""
    if "exports_data" not in effects_of(tool):
        return False
    from tranibor_core.restricted import is_marked

    from ..db.models import WorkItem

    item = await session.get(WorkItem, run.work_item_id) if run.work_item_id else None
    return is_marked(item)
