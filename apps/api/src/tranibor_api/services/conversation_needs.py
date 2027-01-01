# SPDX-License-Identifier: Apache-2.0
"""The need tools of an assistant's conversation (ADR 0133 point 2): the agent names a NEED where a plain
agent names a connector, and sees `<need>__<operation>`, never a connector's slug. The installation binds each
need to a connector of the organisation; changing the binding changes neither the instructions nor the tool
names the model reads.

A conversation without an installation, and every `mcp_servers` entry that names no bound need, go the plain
way (`agent_sessions.session_tools`). A need that is unbound or disabled offers no tool, and an operation
the installation switched off (`disabled_operations`, OR-1210, ADR 0281) is never one of its tools: not
offered to a turn, a task step or a proposal, and refused when a proposal made before is confirmed. The same
connector keeps every operation its rule allows for any other binding, agent or assistant.

A discussion runs in the person's personal space, and so does a step of one of the installation's tasks
(`assistant_tasks`, the subscriber's space). No administrator selects that space on a `selected_projects`
connector (ADR 0074), so before S63-89 both lost a need bound to such a connector (#2671). A binding an
administrator made or confirmed while the connector was `selected_projects` (`lifts_availability`, set by
`assistants.bind`, where only SET_AVAILABILITY binds such a connector) now reaches it from both, whatever
the projects it is turned on for. Any other binding follows the connector's availability: one made while the
connector was open to every project is cut off when an administrator restricts it later, and the readiness
says so (`assistant_reach.unlifted_item`). The organisation's operation policy and the binding's identity
mode still apply. A write governed in the console under the connector's own identity is never lifted: it
becomes an action of the person's space, which `actions.propose` and `effects._decided` judge against that
space, so `governed_proposable` reads the connector's availability (`through_binding=False`) and the
readiness names what it leaves out (`assistant_reach.unproposable_item`).

A step of one of the installation's tasks (S63-13) runs the same agent: `task_need_tools` gives it the same
`<need>__<operation>` read tools, so the instructions name the same tools in a conversation and in a task."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AgentSessionRecord, AssistantToolBinding, OrgConnector, Project
from .broker import SEPARATOR, BrokerTool, Selection, selection_of_spec, tools_of_selection
from .connector_persons import groups_of_user

if TYPE_CHECKING:
    from ..schemas import AgentSpec


async def _bindings(
    session: AsyncSession, installation_id: str
) -> dict[str, tuple[AssistantToolBinding, str]]:
    """need -> (its binding, name of the connector it is bound to)."""
    rows = await session.execute(
        select(AssistantToolBinding, OrgConnector.name)
        .join(OrgConnector, OrgConnector.id == AssistantToolBinding.connector_id)
        .where(AssistantToolBinding.installation_id == installation_id)
    )
    return {b.need: (b, connector) for b, connector in rows.all()}


Reached = list[tuple[str, AssistantToolBinding, list[BrokerTool]]]


async def _reached_needs(
    session: AsyncSession,
    installation_id: str,
    selection: Selection,
    project: Project,
    *,
    through_binding: bool = True,
    person: frozenset[str] | None = None,
) -> tuple[set[str], Reached]:
    """The entries of `selection` that name a bound need, and for each ENABLED one its binding and every tool
    (read or write) the agent's grants reach through the connector the need is bound to. `through_binding`
    False, or a binding that does not lift it: the connector's `selected_projects` availability is read
    against `project` (module docstring)."""
    bindings = await _bindings(session, installation_id)
    needs = {name: grants for name, grants in selection.items() if name in bindings}
    reached: Reached = []
    for need, grants in needs.items():
        binding, connector = bindings[need]
        if not binding.enabled:
            continue
        # S63-89: a binding an administrator made while the connector was `selected_projects` reaches it
        # from the installation's discussions and tasks, both run in a personal space no administrator
        # selected. Any other binding follows the connector's availability (ADR 0074).
        lifted = through_binding and binding.lifts_availability
        bound = frozenset({connector}) if lifted else frozenset()
        # The binding names an instance of the organisation's, never what `project` calls by that name.
        tools = await tools_of_selection(
            session, {connector: grants}, project, bound=bound, person=person, organisational=True
        )
        # OR-1210 (ADR 0281): what the connector's rule allows, less what this installation switched off.
        # The broker already dropped what the rule forbids; nothing here adds a tool back.
        off = set(binding.disabled_operations or [])
        reached.append(
            (
                need,
                binding,
                [
                    replace(t, name=f"{need}{SEPARATOR}{t.operation.name}")
                    for t in tools.values()
                    if t.operation.name not in off
                ],
            )
        )
    return set(needs), reached


async def _reached(
    session: AsyncSession,
    record: AgentSessionRecord,
    spec: AgentSpec,
    project: Project,
    *,
    through_binding: bool = True,
) -> tuple[AgentSpec, Reached]:
    """The spec without the servers that name a bound need, and for each ENABLED need its binding and every
    tool (read or write) the agent's grants reach through the connector the need is bound to."""
    if not record.installation_id:
        return spec, []
    selection = selection_of_spec(spec.model_dump(mode="json"))
    person = await groups_of_user(session, project.org_id, record.user_id)
    needs, reached = await _reached_needs(
        session, record.installation_id, selection, project, through_binding=through_binding, person=person
    )
    if not needs:
        return spec, []
    plain = spec.model_copy(update={"mcp_servers": [s for s in spec.mcp_servers if s.connector not in needs]})
    return plain, reached


def _reads(reached: Reached) -> dict[str, BrokerTool]:
    return {t.name: t for _, _, found in reached for t in found if not t.is_write and not t.needs_approval}


async def task_need_tools(
    session: AsyncSession,
    installation_id: str,
    spec: dict[str, Any],
    project: Project,
    person: frozenset[str] | None = None,
) -> tuple[dict[str, Any], dict[str, BrokerTool]]:
    """A task step's stored agent spec without the servers that name a bound need, and the read tools those
    needs reach: what a conversation of the same installation is offered (`need_tools`), the same lift of
    `selected_projects` included (module docstring). A task reads; a write it needs is a proposal the person
    confirms in a conversation (ADR 0137 point 3)."""
    needs, reached = await _reached_needs(
        session, installation_id, selection_of_spec(spec), project, person=person
    )
    if not needs:
        return spec, {}
    servers = [
        s
        for s in spec.get("mcp_servers") or []
        if not (isinstance(s, dict) and str(s.get("connector") or "") in needs)
    ]
    return {**spec, "mcp_servers": servers}, _reads(reached)


async def need_tools(
    session: AsyncSession, record: AgentSessionRecord, spec: AgentSpec, project: Project
) -> tuple[AgentSpec, dict[str, BrokerTool]]:
    """The spec without the servers that name a bound need, and the read tools those needs reach."""
    plain, reached = await _reached(session, record, spec, project)
    return plain, _reads(reached)


#: What a conversation can execute once the person confirms (S63-10): the identities `acting=` supports.
EXECUTABLE_IDENTITIES = ("user_exchange", "user_consent")


async def write_tools(
    session: AsyncSession,
    record: AgentSessionRecord,
    spec: AgentSpec,
    project: Project,
    *,
    approval: str,
    identities: tuple[str, ...] = EXECUTABLE_IDENTITIES,
    through_binding: bool = True,
) -> dict[str, tuple[str, BrokerTool]]:
    """`<need>__<operation>` -> (need, tool) of the write operations of the needs whose binding carries this
    `approval` and one of these `identities`. An operation whose organisation policy is `approval` is a
    governed action already and is left out. `through_binding` False: only the connectors `project` itself
    reaches (a governed action is judged in that space, module docstring)."""
    _, reached = await _reached(session, record, spec, project, through_binding=through_binding)
    return {
        t.name: (need, t)
        for need, binding, found in reached
        if binding.approval == approval and binding.identity in identities
        for t in found
        if t.is_write and not t.needs_approval
    }


#: The suffix of a read operation that previews a write: `<operation>_preview` (S63-10). A source that
#: serves one returns what the write would change, and the proposal shows it as the action's diff.
PREVIEW_SUFFIX = "_preview"


async def previews(
    session: AsyncSession, record: AgentSessionRecord, spec: AgentSpec, project: Project
) -> dict[str, BrokerTool]:
    """`<need>__<operation>` of a WRITE -> the read tool of the same need that previews it, when there is
    one."""
    _, reached = await _reached(session, record, spec, project)
    found: dict[str, BrokerTool] = {}
    for _need, _binding, tools in reached:
        by_operation = {t.operation.name: t for t in tools}
        for t in tools:
            preview = by_operation.get(t.operation.name + PREVIEW_SUFFIX)
            if t.is_write and preview is not None and not preview.is_write and not preview.needs_approval:
                found[t.name] = preview
    return found


async def need_identities(session: AsyncSession, record: AgentSessionRecord) -> dict[str, str]:
    """connector name -> the identity of the BINDING (`assistant_tool_bindings.identity`, ADR 0135) of each
    enabled need, for the needs that call as the person (`user_exchange`, `user_consent`). The agent's
    entry names a need, not a connector, so the mode comes from the binding, not from the spec."""
    if not record.installation_id:
        return {}
    rows = await session.execute(
        select(OrgConnector.name, AssistantToolBinding.identity)
        .join(OrgConnector, OrgConnector.id == AssistantToolBinding.connector_id)
        .where(
            AssistantToolBinding.installation_id == record.installation_id,
            AssistantToolBinding.enabled.is_(True),
            AssistantToolBinding.identity != "service",
        )
    )
    return dict(rows.all())


async def identities_of(session: AsyncSession, record: AgentSessionRecord, spec: AgentSpec) -> dict[str, str]:
    """connector name -> identity for a conversation's tool calls: what the agent version's entries pick, and
    over it what the bindings of the installation's needs say."""
    picked = {
        server.connector: server.identity
        for server in spec.mcp_servers
        if server.identity and server.connector
    }
    return {**picked, **await need_identities(session, record)}


async def tools_reachable_by_needs(
    session: AsyncSession, installation_id: str, spec: AgentSpec, project: Project
) -> list[BrokerTool]:
    """Every tool, read or write, the needs of an installation's conversations reach through the connectors
    they are bound to, for a person of every group: what a conversation CAN reach, not what this person's
    groups open (the data class of a conversation, ADR 0351 §4)."""
    from .connector_persons import EVERY_GROUP

    _, reached = await _reached_needs(
        session,
        installation_id,
        selection_of_spec(spec.model_dump(mode="json")),
        project,
        person=EVERY_GROUP,
    )
    return [tool for _, _, found in reached for tool in found]
