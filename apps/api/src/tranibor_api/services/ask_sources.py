# SPDX-License-Identifier: Apache-2.0
"""The MCP servers an administrator opens to Ask, each member calling as themselves (S63-118, ADR 0277).

Ask declares no need and names no server (ADR 0236), so a discussion had no MCP tool at all. The platform
gives the house assistant one rule instead: an organisation administrator **opens** a connector to Ask
(`org_connectors.offered_to_ask`), and every discussion of the house assistant is then offered that
connector's operations as `<connector>__<operation>`.

- Every operation of an opened connector is offered (ADR 0282, owner decision of 2026-12-10): the service that
  exposes the MCP server applies the person's own rights, so the organisation's per-operation policy, the
  plugin's approval floor and an operation's project groups no longer filter. What still holds: a plugin
  server's undeclared tool, an operation whose definition drifted and awaits review (ADR 0254), the
  connector's `user_groups` (ADR 0279), a read-only token's discussion proposing no write, the `exports_data`
  refusal after a restricted read. A read is called; a write is a PROPOSAL the person confirms, then run as
  them (S63-121, ADR 0277 amendment: `conversation_actions`).
- A connector that declares `config.lists_per_person` is offered what its server lists for the person, within
  the operations in force (`ask_person_listing`, ADR 0285): the discovery was the administrator's view.
- Only connectors that call as the person: `user_consent` or `user_exchange`, or `member_secret`, a plugin's
  server that answers no call without the member's own token (ADR 0334 §10: its `required` member fields, so
  no organisation-level token answers instead). There is never a fallback to the connector's own identity
  (ADR 0135); a connector that answers under its own identity only reaches a member's recipes through an
  administrator's grant (`automation_grants`), never Ask.
- Opening a connector lifts its `selected_projects` availability for Ask's discussions, as the binding lift
  of S63-89 does (`conversation_needs`): a discussion runs in a personal space no administrator selects.
- At most `ask_source_tool_cap` tools a turn, taken round-robin across connectors, so one large server does
  not crowd the others out. What is left out is named on the administrator's page. Past
  `ask_direct_tool_tokens`, or past the cap, the platform's loop names them all in an index instead and leaves
  none out (ADR 0296, `conversation_tool_index`); a runner's turn keeps the list and the cap.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.secrets import SecretNotFound

from ..audit import record as audit
from ..config import get_settings
from ..db.models import (
    AgentSessionRecord,
    AssistantInstallation,
    ConnectorOperation,
    Organization,
    OrgConnector,
    Project,
)
from ..errors import ApiError, forbidden, not_found
from ..rbac import Principal
from ..schemas.agent_sessions import ConversationSource, ConversationSourceList
from ..schemas.ask_sources import (
    AskConnector,
    AskConnectorList,
    AskConnectorOffer,
    AskLeftOut,
    NotOfferable,
    ReachIdentity,
)
from ..secret_store import SecretStoreUnavailable, get_secret_store
from . import member_secrets
from .ask_identity_probe import IdentityVerdict, check_identity
from .broker import SEPARATOR, BrokerTool, tools_of_selection
from .catalogue_rights import CatalogueAction, decide, exclusive_refusal, not_reserved
from .connected_accounts import CONNECTED, RECONNECT, connect_url, consent_settings
from .connected_accounts import account_state as consent_account_state
from .connector_persons import groups_of_user
from .connector_view import title_of, website_of
from .connectors import held_back, human_floor
from .egress import egress_scope
from .identity_exchange import USER_CONSENT, USER_EXCHANGE, refresh_secret_name, supports_identity
from .mcp_gateway import GATEWAY_TYPE, OUTPOST_TYPE
from .mcp_interfaces import for_the_model
from .mcp_probe import EgressNeeded, ProbeFailure
from .member_secrets import MEMBER_SECRET
from .org_connector_access import may_use
from .platform_network import PlatformNetworkRefused, enforce_connector_call, refusal_error
from .plugin_servers import server_endpoint

#: A tool name the model APIs accept.
_PORTABLE = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
MAX_TOOL_NAME = 64
#: A connector with this name would make its tools collide with a turn's proposals (`launch__<name>`).
RESERVED_CONNECTORS = frozenset({"launch"})

_WHY = {
    "own_identity_only": "it answers under its own identity only, and Ask always reads as the person",
    "outpost": "a person's identity never goes through an outpost",
    "gateway": "a person's identity never goes through the MCP gateway",
    "not_mcp": "it is not an MCP server",
}


def reach_identity(connector: OrgConnector) -> str | None:
    """How Ask would call `connector` as the person: `user_consent` when its consent settings are complete,
    else `user_exchange` when it declares it with an audience, else `member_secret` when its server requires
    the member's own token on every call (ADR 0334 §10), else None."""
    if connector.type in (OUTPOST_TYPE, GATEWAY_TYPE):
        return None  # a person's identity never goes through an outpost or the gateway (ADR 0135)
    if consent_settings(connector) is not None:
        return USER_CONSENT
    if supports_identity(connector, USER_EXCHANGE):
        return USER_EXCHANGE
    if member_secrets.identifies_the_person(connector):
        return MEMBER_SECRET
    return None


def _identity_of(connector: OrgConnector) -> ReachIdentity | None:
    return cast(ReachIdentity | None, reach_identity(connector))


def not_offerable(connector: OrgConnector) -> str | None:
    """Why `connector` cannot be opened to Ask, or None: a code of `NotOfferable`."""
    if connector.kind != "mcp":
        return "not_mcp"
    if connector.type == OUTPOST_TYPE:
        return "outpost"
    if connector.type == GATEWAY_TYPE:
        return "gateway"
    if reach_identity(connector) is None:
        return "own_identity_only"
    return None


async def is_house(session: AsyncSession, record: AgentSessionRecord) -> bool:
    """Whether the conversation runs the house assistant (plugin and assistant of `ask_install`)."""
    from .ask_install import ASSISTANT, PLUGIN

    if not record.installation_id:
        return False
    installation = await session.get(AssistantInstallation, record.installation_id)
    return installation is not None and (installation.plugin, installation.assistant_name) == (
        PLUGIN,
        ASSISTANT,
    )


@dataclass(frozen=True)
class Chosen:
    """What a cap and the names let through: operation names per connector, and what was left out."""

    operations: dict[str, list[str]]
    left_out: dict[str, list[AskLeftOut]]


def choose(operations: dict[str, list[str]], cap: int, writes: dict[str, list[str]] | None = None) -> Chosen:
    """Round-robin over the connectors (by name), each one's operations by name, until `cap` tools. A
    connector's reads come before its writes. A name the model APIs refuse and a reserved connector are left
    out first; the rest beyond the cap are `over_cap`."""
    writes = writes or {}
    queues: dict[str, list[str]] = {}
    left: dict[str, list[AskLeftOut]] = {}
    for connector in sorted(set(operations) | set(writes)):
        queue: list[str] = []
        for operation in [*sorted(operations.get(connector, [])), *sorted(writes.get(connector, []))]:
            tool = f"{connector}{SEPARATOR}{operation}"
            if connector in RESERVED_CONNECTORS:
                left.setdefault(connector, []).append(AskLeftOut(tool=tool, reason="reserved"))
            elif len(tool) > MAX_TOOL_NAME or not set(tool) <= _PORTABLE:
                left.setdefault(connector, []).append(AskLeftOut(tool=tool, reason="bad_name"))
            else:
                queue.append(operation)
        queues[connector] = queue
    chosen: dict[str, list[str]] = {c: [] for c in queues}
    taken = 0
    depth = 0
    while taken < cap and any(depth < len(q) for q in queues.values()):
        for connector, queue in queues.items():
            if depth < len(queue) and taken < cap:
                chosen[connector].append(queue[depth])
                taken += 1
        depth += 1
    for connector, queue in queues.items():
        for operation in queue[len(chosen[connector]) :]:
            left.setdefault(connector, []).append(
                AskLeftOut(tool=f"{connector}{SEPARATOR}{operation}", reason="over_cap")
            )
    return Chosen({c: ops for c, ops in chosen.items() if ops}, left)


async def _opened(session: AsyncSession, org_id: str) -> list[OrgConnector]:
    """The organisation's connectors an administrator opened to Ask and that can be called as the person."""
    rows = (
        await session.execute(
            select(OrgConnector)
            .where(OrgConnector.org_id == org_id, OrgConnector.offered_to_ask.is_(True), not_reserved())
            .order_by(OrgConnector.name)
        )
    ).scalars()
    return [c for c in rows if not_offerable(c) is None]


def _is_offered(connector: OrgConnector, operation: ConnectorOperation) -> bool:
    """Whether Ask offers an operation of an opened connector (ADR 0282): every one, the service that exposes
    the connector deciding what the person may do there. Only integrity holds one back (`held_back`), and what
    the server reserves to its own interface is no model's to call (ADR 0353)."""
    return held_back(connector, operation) is None and for_the_model(operation.interface)


async def _org_operations(
    session: AsyncSession, connectors: list[OrgConnector]
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """connector name -> its read operations, and its write operations, an organisation's policy lets Ask
    call and propose (every one the service decides on, ADR 0282)."""
    if not connectors:
        return {}, {}
    by_id = {c.id: c for c in connectors}
    rows = (
        await session.execute(
            select(ConnectorOperation).where(ConnectorOperation.connector_id.in_(list(by_id)))
        )
    ).scalars()
    reads: dict[str, list[str]] = {c.name: [] for c in connectors}
    writes: dict[str, list[str]] = {c.name: [] for c in connectors}
    for operation in rows:
        connector = by_id[operation.connector_id]
        if not _is_offered(connector, operation):
            continue
        (writes if operation.access == "write" else reads)[connector.name].append(operation.name)
    return reads, writes


async def _forbidden_reads(
    session: AsyncSession, connectors: list[OrgConnector], reads: dict[str, list[str]]
) -> dict[str, int]:
    """connector name -> how many of its `reads` the organisation's policy forbids: what a schedule does not
    read (S108-02, ADR 0356 §1), counted before any project's narrowing."""
    if not connectors:
        return {}
    by_id = {c.id: c for c in connectors}
    rows = (
        await session.execute(
            select(ConnectorOperation).where(ConnectorOperation.connector_id.in_(list(by_id)))
        )
    ).scalars()
    counted: dict[str, int] = {}
    for operation in rows:
        connector = by_id[operation.connector_id]
        if operation.name in reads[connector.name] and (
            human_floor(connector, operation.name, operation.policy) == "forbidden"
        ):
            counted[connector.name] = counted.get(connector.name, 0) + 1
    return counted


async def shared_definition_tokens(session: AsyncSession, org_id: str) -> int:
    """An estimate of the tokens of the tools every member of the organisation is offered alike (tier 0 of
    the prompt cache, ADR 0283): the definitions of the operations of the open connectors that no group and
    no per-person listing narrows, within the cap `reach` applies. The estimate is `characters / 4` of each
    definition as the model reads it (name, description, schema), the one `estimate_tokens` uses; the gauge
    `tranibor_ask_tool_definition_tokens` says how much of every request the stable prefix is."""
    from .ask_person_listing import declares
    from .conversation_tool_index import definition_tokens, index_line

    connectors = await _opened(session, org_id)
    if not connectors:
        return 0
    reads, writes = await _org_operations(session, connectors)
    cap, by_index = await _room(session, connectors, reads, writes)
    chosen = choose(reads, cap, writes=writes)
    shared = {c.id: c for c in connectors if not (c.user_groups or []) and not declares(c)}
    rows = (
        await session.execute(
            select(ConnectorOperation).where(ConnectorOperation.connector_id.in_(list(shared)))
        )
    ).scalars()
    tokens = 0
    for operation in rows:
        connector = shared[operation.connector_id]
        if operation.name not in chosen.operations.get(connector.name, []):
            continue
        if by_index:  # the line of the index is what every call carries (ADR 0296)
            name = f"{connector.name}{SEPARATOR}{operation.name}"
            line = index_line(name, operation.description, write=operation.access == "write")
            tokens += len(line) // 4
        else:
            tokens += definition_tokens(connector.name, operation)
    return tokens


async def _room(
    session: AsyncSession,
    connectors: list[OrgConnector],
    reads: dict[str, list[str]],
    writes: dict[str, list[str]],
) -> tuple[int, bool]:
    """How many of these tools a turn of the platform's loop gets, and whether it gets them by index, which
    leaves none out (ADR 0296)."""
    from .conversation_tool_index import definition_tokens, indexed

    settings = get_settings()
    names = {c.id: c.name for c in connectors}
    offered = {(c, o) for side in (reads, writes) for c, found in side.items() for o in found}
    rows = (
        await session.execute(
            select(ConnectorOperation).where(ConnectorOperation.connector_id.in_(list(names)))
        )
    ).scalars()
    kept = [(names[o.connector_id], o) for o in rows if (names[o.connector_id], o.name) in offered]
    tokens = sum(definition_tokens(connector, operation) for connector, operation in kept)
    by_index = indexed(
        tokens, len(kept), limit=settings.ask_direct_tool_tokens, cap=settings.ask_source_tool_cap
    )
    return (len(kept) if by_index else settings.ask_source_tool_cap), by_index


@dataclass(frozen=True)
class Reach:
    """What a house-assistant turn reaches through the connectors opened to Ask."""

    #: `<connector>__<operation>` -> the read tools the turn calls.
    reads: dict[str, BrokerTool]
    #: The write tools the turn may PROPOSE (the person confirms, S63-121).
    writes: dict[str, BrokerTool]
    #: A write's name -> its `<operation>_preview` read, taken before the cap: a preview never takes a slot.
    previews: dict[str, BrokerTool]
    #: connector name -> the identity it is called under (the person's).
    identities: dict[str, str]
    #: The turn names these tools in an index and loads the ones it needs (ADR 0296): none is left out.
    indexed: bool = False


_NOTHING = Reach({}, {}, {}, {})


async def reach(
    session: AsyncSession, record: AgentSessionRecord, project: Project, *, by_index: bool = False
) -> Reach:
    """What a house-assistant turn is offered through the connectors opened to Ask: `<connector>__<operation>`
    tools, capped, the reads and the writes it may propose, and the identity each connector is called under
    (the person's). Empty for any other assistant. A write is not offered to a discussion opened with a
    read-only token. One that sends data out (`exports_data`) stays offered after the discussion read
    restricted content and is refused when proposed (`conversation_actions.propose`, ADR 0253 §1, ADR 0283):
    the list of tools never changes with the taint, so the prompt cache's prefix holds. `by_index`: the caller
    can name tools in an index and load them (ADR 0296), so a set too large to send whole is not capped."""
    from .conversation_origin import writes_allowed
    from .conversation_tool_index import definition_tokens, indexed

    if not await is_house(session, record):
        return _NOTHING
    connectors = await _opened(session, project.org_id)
    if not connectors:
        return _NOTHING
    found = await _found(session, project, connectors, record.user_id)
    # A server that lists by person (`config.lists_per_person`, ADR 0285) is asked what it lists for this
    # one, and only those operations are offered: the discovery was the administrator's view. Never for
    # `reached_write`: the server judges again at the call.
    found = await _listed_for_the_person(session, record, connectors, found)
    may_write = writes_allowed(record)
    reads: dict[str, BrokerTool] = {}
    writes: dict[str, BrokerTool] = {}
    for name, tool in found.items():
        if tool.needs_approval:
            continue
        if not tool.is_write:
            reads[name] = tool
        elif may_write:
            writes[name] = tool

    def by_connector(tools: dict[str, BrokerTool]) -> dict[str, list[str]]:
        grouped: dict[str, list[str]] = {}
        for tool in tools.values():
            grouped.setdefault(tool.connector.name, []).append(tool.operation.name)
        return grouped

    settings = get_settings()
    every = [*reads.values(), *writes.values()]
    searched = by_index and indexed(
        sum(definition_tokens(t.connector.name, t.operation) for t in every),
        len(every),
        limit=settings.ask_direct_tool_tokens,
        cap=settings.ask_source_tool_cap,
    )
    cap = max(len(every), 1) if searched else settings.ask_source_tool_cap
    chosen = choose(by_connector(reads), cap, writes=by_connector(writes))
    picked = {
        f"{connector}{SEPARATOR}{operation}"
        for connector, operations in chosen.operations.items()
        for operation in operations
    }
    kept_writes = {n: t for n, t in writes.items() if n in picked}
    identities = {
        c.name: mode
        for c in connectors
        if c.name in chosen.operations and (mode := reach_identity(c)) is not None
    }
    shown = {
        name: found[f"{tool.connector.name}{SEPARATOR}{tool.operation.name}_preview"]
        for name, tool in kept_writes.items()
        if f"{tool.connector.name}{SEPARATOR}{tool.operation.name}_preview" in reads
    }
    return Reach({n: t for n, t in reads.items() if n in picked}, kept_writes, shown, identities, searched)


async def _found(
    session: AsyncSession, project: Project, connectors: list[OrgConnector], user_id: str | None
) -> dict[str, BrokerTool]:
    """Every operation of the opened `connectors` a person reaches from `project`, before any cap."""
    names = [c.name for c in connectors]
    # The service that exposes each connector decides what the person may do (ADR 0282): the organisation's
    # policy, the project's narrowing and the operations' groups do not filter, an undeclared tool and a
    # drifted definition do. `bound` lifts the `selected_projects` availability, as a binding does for a need
    # (S63-89).
    # A connector restricted to groups (ADR 0279) is offered to the discussion of a member only.
    return await tools_of_selection(
        session,
        {name: ["*"] for name in names},
        project,
        bound=frozenset(names),
        person=await groups_of_user(session, project.org_id, user_id),
        service_decides=True,
    )


async def person_reach(
    session: AsyncSession, project: Project, user_id: str | None
) -> tuple[dict[str, BrokerTool], dict[str, str]]:
    """Every tool a person may call or propose in Ask from `project`, `<connector>__<operation>`, and the
    identity each connector is called under: the selection of `reach`, with no cap, since nothing of it goes
    to a model (a recipe's script, ADR 0334 §1, `recipe_tools`), and without the per-person listing of ADR
    0285, which the server judges again at the call. An operation under approval is left out, as `reach`
    leaves it out."""
    connectors = await _opened(session, project.org_id)
    if not connectors or not user_id:
        return {}, {}
    found = await _found(session, project, connectors, user_id)
    identities = {c.name: mode for c in connectors if (mode := reach_identity(c)) is not None}
    return {n: t for n, t in found.items() if not t.needs_approval}, identities


async def _listed_for_the_person(
    session: AsyncSession,
    record: AgentSessionRecord,
    connectors: list[OrgConnector],
    found: dict[str, BrokerTool],
) -> dict[str, BrokerTool]:
    """`found` without the operations of a connector that lists by person which that person's listing does
    not name (ADR 0285). The operations stay the discovered ones: a listing only chooses among them."""
    from . import ask_person_listing

    listings = await ask_person_listing.listed(session, record, connectors)
    if not listings:
        return found
    await ask_person_listing.count_undiscovered(session, connectors, listings)
    return {
        name: tool
        for name, tool in found.items()
        if (names := listings.get(tool.connector.name)) is None or tool.operation.name in names
    }


async def reach_tools(
    session: AsyncSession, record: AgentSessionRecord, project: Project
) -> tuple[dict[str, BrokerTool], dict[str, str]]:
    """The reads of `reach` and the identities of the connectors they come from."""
    found = await reach(session, record, project)
    return found.reads, found.identities


async def reached_write(
    session: AsyncSession, record: AgentSessionRecord, project: Project, connector: str, operation: str
) -> tuple[BrokerTool, str] | None:
    """The write a person confirms, read again at confirmation (no cap: what was proposed stays confirmable):
    the same filters as `reach`, and the identity it runs under. `None` when it is no longer offerable."""
    from .conversation_origin import writes_allowed

    if not await is_house(session, record) or not writes_allowed(record):
        return None
    connectors = [c for c in await _opened(session, project.org_id) if c.name == connector]
    if not connectors:
        return None
    found = await tools_of_selection(
        session,
        {connector: [operation]},
        project,
        bound=frozenset({connector}),
        person=await groups_of_user(session, project.org_id, record.user_id),  # ADR 0279, as `reach`
        service_decides=True,  # ADR 0282, as `reach`
        for_an_interface=True,  # ADR 0353: what its server's interface proposed, never a model
    )
    tool = found.get(f"{connector}{SEPARATOR}{operation}")
    mode = reach_identity(connectors[0])
    if tool is None or mode is None or tool.needs_approval or not tool.is_write:
        return None
    return tool, mode


async def reached_operation(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    connector: str,
    operation: str,
    *,
    for_an_interface: bool = False,
) -> tuple[BrokerTool, str] | None:
    """One operation of a connector opened to Ask, read or write, as `reach` would offer it to this
    discussion's person (the same filters: opened, called as the person, their groups, ADR 0282), and the
    identity it is called under; `None` when it is not offered to them. What a recipe's form reads a column's
    values from (S102-05, ADR 0334 §5): its caller refuses a write. `for_an_interface`: what the connector's
    own interface calls (ADR 0353), the tools the server keeps from the model included."""
    if not await is_house(session, record):
        return None
    connectors = [c for c in await _opened(session, project.org_id) if c.name == connector]
    if not connectors:
        return None
    found = await tools_of_selection(
        session,
        {connector: [operation]},
        project,
        bound=frozenset({connector}),
        person=await groups_of_user(session, project.org_id, record.user_id),  # ADR 0279, as `reach`
        service_decides=True,  # ADR 0282, as `reach`
        for_an_interface=for_an_interface,
    )
    tool = found.get(f"{connector}{SEPARATOR}{operation}")
    mode = reach_identity(connectors[0])
    if tool is None or mode is None:
        return None
    return tool, mode


def _description(connector: OrgConnector) -> str | None:
    if connector.description:
        return connector.description
    described = (connector.server_info or {}).get("description")
    return str(described) if isinstance(described, str) and described else None


async def _house_installation(session: AsyncSession, org_id: str) -> str | None:
    from .ask_install import ASSISTANT, PLUGIN

    return (
        await session.execute(
            select(AssistantInstallation.slug)
            .where(
                AssistantInstallation.org_id == org_id,
                AssistantInstallation.plugin == PLUGIN,
                AssistantInstallation.assistant_name == ASSISTANT,
            )
            .order_by(AssistantInstallation.slug)
            .limit(1)
        )
    ).scalar_one_or_none()


async def admin_view(
    session: AsyncSession, principal: Principal, organisation: Organization
) -> AskConnectorList:
    """Every connector of the organisation, whether Ask is offered it, how, and what of it is left out."""
    connectors = list(
        (
            await session.execute(
                select(OrgConnector)
                .where(OrgConnector.org_id == organisation.id, not_reserved())  # never Ask's (ADR 0393)
                .order_by(OrgConnector.name)
            )
        ).scalars()
    )
    offerable = [c for c in connectors if not_offerable(c) is None]
    reads, writes = await _org_operations(session, offerable)
    forbidden_reads = await _forbidden_reads(session, offerable, reads)
    cap = get_settings().ask_source_tool_cap
    # What every open connector gets of the cap; a closed one is offered nothing. A write takes a slot after
    # its connector's reads; `read_operations` and `offered_operations` count reads only.
    opened = {c.name for c in offerable if c.offered_to_ask}
    open_reads = {n: ops for n, ops in reads.items() if n in opened}
    open_writes = {n: ops for n, ops in writes.items() if n in opened}
    room, _ = await _room(session, [c for c in offerable if c.name in opened], open_reads, open_writes)
    now = choose(open_reads, room, writes=open_writes)
    items: list[AskConnector] = []
    for connector in connectors:
        reason = not_offerable(connector)
        offered = connector.offered_to_ask and reason is None
        items.append(
            AskConnector(
                name=connector.name,
                title=title_of(connector)[0],
                website_url=website_of(connector)[0],
                description=_description(connector),
                identity=None if reason else _identity_of(connector),
                not_offerable=cast(NotOfferable | None, reason),
                availability=connector.availability,
                offered=offered,
                read_operations=len(reads.get(connector.name, [])),
                offered_operations=(
                    len([o for o in now.operations.get(connector.name, []) if o in reads[connector.name]])
                    if offered
                    else 0
                ),
                left_out=now.left_out.get(connector.name, []) if offered else [],
                user_groups=list(connector.user_groups or []),
                scheduled_reads=connector.scheduled_reads,
                forbidden_reads=forbidden_reads.get(connector.name, 0),
            )
        )
    return AskConnectorList(
        items=items,
        tool_cap=cap,
        can_change=decide(principal, organisation.slug, CatalogueAction.SET_AVAILABILITY).allowed,
        ask_installation=await _house_installation(session, organisation.id),
    )


async def _connector(session: AsyncSession, organisation: Organization, name: str) -> OrgConnector:
    found = (
        await session.execute(
            select(OrgConnector).where(OrgConnector.org_id == organisation.id, OrgConnector.name == name)
        )
    ).scalar_one_or_none()
    if found is None:
        raise not_found("Connector", name)
    return found


def _require_decider(principal: Principal, organisation: Organization) -> None:
    decision = decide(principal, organisation.slug, CatalogueAction.SET_AVAILABILITY)
    if not decision.allowed:
        raise forbidden(decision.reason or "refused")


async def offer(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    name: str,
    body: AskConnectorOffer | None = None,
) -> AskConnector:
    """Opens `name` to Ask (idempotent). It lifts the availability for Ask: the right to set it is needed.

    Going from closed to open, the connector's server is asked whether it enforces identity (ADR 0286): one
    that lists its tools to a request with no credential or a forged token is refused (422) unless the body
    accepts it (`accept_open_listing`, with a `reason`, audited); one that cannot be asked is 502."""
    _require_decider(principal, organisation)
    connector = await _connector(session, organisation, name)
    if connector.exclusive_project_id is not None:
        raise exclusive_refusal(name)
    reason = not_offerable(connector)
    if reason is not None:
        raise ApiError(
            422,
            "Not offerable to Ask",
            f"`{name}` cannot be opened to Ask: {_WHY[reason]}",
            extra={"code": "not_offerable", "reason": reason},
        )
    if not connector.offered_to_ask:
        override = body is not None and body.accept_open_listing
        verdict = await _identity_enforced(session, principal, organisation, connector, override)
        connector.offered_to_ask = True
        await session.flush()
        await audit(
            session,
            principal,
            "ask.connector.offered",
            org_id=organisation.id,
            target_type="org_connector",
            target_id=connector.id,
            connector=name,
            availability=connector.availability,
            identity=reach_identity(connector),
            probe=_probe_summary(verdict),
            **(
                {"override": "accept_open_listing", "reason": (body.reason or "").strip()}
                if override and body
                else {}
            ),
        )
    shown = await admin_view(session, principal, organisation)
    return next(item for item in shown.items if item.name == name)


def _probe_summary(verdict: IdentityVerdict) -> dict[str, object]:
    """What the audit keeps of a probe: what was sent and what came back, never a token."""
    return {
        "enforced": verdict.enforced,
        "reason": verdict.reason,
        "attempts": [{"sent": sent, "status": status} for sent, status in verdict.attempts],
        **({"note": verdict.note} if verdict.note else {}),
    }


_REFUSED = {
    "unauthenticated_listing": "it listed its tools to a request with no credential",
    "forged_token_accepted": "it listed its tools to a forged token that no identity provider issued",
    "foreign_audience_accepted": "it listed its tools to a token issued for another audience",
}


async def _identity_enforced(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    connector: OrgConnector,
    override: bool,
) -> IdentityVerdict:
    """Asks the connector's server whether it enforces identity (ADR 0286). Raises 502 `probe_failed` when it
    cannot be asked, 422 `identity_not_enforced` (audited and committed first) when it does not and the
    administrator did not accept that; otherwise answers the verdict."""
    settings = get_settings()
    try:
        # A plugin's server has no address in its configuration (a `url` there is the application's behind
        # it): the platform wrote it when it declared the server.
        served = await server_endpoint(session, connector)
        url = served[0] if served else str((connector.config or {}).get("url") or "")
        if not url:
            raise ProbeFailure("the connector has no address")
        async with egress_scope(session, organisation, "api", f"org-connector:{connector.name}"):
            await enforce_connector_call(session, connector, polite=False)
            verdict = await check_identity(connector, settings, url=url)
    except PlatformNetworkRefused as refused:
        raise refusal_error(refused) from refused
    except EgressNeeded as needed:
        raise ApiError(409, "Egress required", str(needed), extra={"code": "egress_required"}) from needed
    except ProbeFailure as failure:
        raise ApiError(
            502,
            "Could not verify the server",
            f"`{connector.name}` could not be asked whether it enforces identity: {failure}. "
            "It was not opened: try again.",
            extra={"code": "probe_failed"},
        ) from failure
    if verdict.reason is None or override:
        return verdict
    await audit(
        session,
        principal,
        "ask.connector.offer_refused",
        org_id=organisation.id,
        target_type="org_connector",
        target_id=connector.id,
        connector=connector.name,
        reason=verdict.reason,
        probe=_probe_summary(verdict),
    )
    # The response is an error and the request is rolled back with it: the refusal must stay in the audit.
    await session.commit()
    raise ApiError(
        422,
        "Identity is not enforced",
        f"`{connector.name}` cannot be opened to Ask: {_REFUSED[verdict.reason]}. Rights are enforced by the "
        "service that exposes the server, which here does not check who calls it. If it checks on each call "
        "and lists publicly by design, an administrator can open it anyway, saying why.",
        extra={"code": "identity_not_enforced", "reason": verdict.reason},
    )


async def set_scheduled_reads(
    session: AsyncSession, principal: Principal, organisation: Organization, name: str, allowed: bool
) -> AskConnector:
    """Whether members' scheduled automations may read `name` in their owner's name (S108-02, ADR 0356 §2,
    idempotent): the right to open a connector to Ask; 422 `not_offerable` for one that cannot call as the
    person. Closing and opening it to Ask leave the value."""
    _require_decider(principal, organisation)
    connector = await _connector(session, organisation, name)
    reason = not_offerable(connector)
    if reason is not None:
        raise ApiError(
            422,
            "Not offerable to Ask",
            f"`{name}` is not one Ask can use: {_WHY[reason]}",
            extra={"code": "not_offerable", "reason": reason},
        )
    if connector.scheduled_reads != allowed:
        connector.scheduled_reads = allowed
        await session.flush()
        await audit(
            session,
            principal,
            "ask.connector.scheduled_reads",
            org_id=organisation.id,
            target_type="org_connector",
            target_id=connector.id,
            connector=name,
            allowed=allowed,
        )
    shown = await admin_view(session, principal, organisation)
    return next(item for item in shown.items if item.name == name)


async def withdraw(
    session: AsyncSession, principal: Principal, organisation: Organization, name: str
) -> None:
    """Closes `name` to Ask (idempotent)."""
    _require_decider(principal, organisation)
    connector = await _connector(session, organisation, name)
    if not connector.offered_to_ask:
        return
    connector.offered_to_ask = False
    await session.flush()
    await audit(
        session,
        principal,
        "ask.connector.withdrawn",
        org_id=organisation.id,
        target_type="org_connector",
        target_id=connector.id,
        connector=name,
    )


async def _signed_in(session: AsyncSession, org_id: str, user_id: str) -> bool:
    """Whether the person's sign-in token is sealed for the organisation (`user_exchange`): its existence
    only; nothing is drawn from the identity provider to say it."""
    name = refresh_secret_name(user_id)
    try:
        return name in await get_secret_store().meta(session, org_id, [name])
    except (SecretNotFound, SecretStoreUnavailable):
        return False


async def _gave_their_token(
    session: AsyncSession, org_id: str, user_id: str, connector: OrgConnector
) -> bool:
    """Whether the person has set every member secret the connector's server requires (existence only)."""
    fields = member_secrets.required(connector)
    names = [member_secrets.secret_name(user_id, connector.name, field) for field in fields]
    try:
        return set(names) <= set(await get_secret_store().meta(session, org_id, names))
    except (SecretNotFound, SecretStoreUnavailable):
        return False


async def person_sources(
    session: AsyncSession, user_id: str, organisation: Organization
) -> ConversationSourceList:
    """The sources a discussion of this person may use and where each stands: `ready`, or what to do."""
    person = await groups_of_user(session, organisation.id, user_id)
    # A source restricted to groups (ADR 0279) is not listed for a person outside them, as it is not offered.
    connectors = [c for c in await _opened(session, organisation.id) if may_use(c.user_groups, person)]
    reads, writes = await _org_operations(session, connectors)
    room, _ = await _room(session, connectors, reads, writes)
    chosen = choose(reads, room, writes=writes)
    items: list[ConversationSource] = []
    for connector in connectors:
        tools = len(chosen.operations.get(connector.name, []))
        mode = reach_identity(connector)
        if tools == 0 or mode is None:
            continue
        url = connect_url(organisation.slug, connector.name)
        if mode == MEMBER_SECRET:
            # ADR 0334 §10: ready once the member gave every token the server requires, in My account.
            given = await _gave_their_token(session, organisation.id, user_id, connector)
            state = "ready" if given else "connect"
            url = await member_secrets.account_url(organisation.slug)
        elif mode == USER_CONSENT:
            account = await consent_account_state(session, organisation.id, user_id, connector)
            state = "ready" if account == CONNECTED else "reconnect" if account == RECONNECT else "connect"
        else:
            state = "ready" if await _signed_in(session, organisation.id, user_id) else "connect"
        items.append(
            ConversationSource(
                connector=connector.name,
                title=title_of(connector)[0],
                website_url=website_of(connector)[0],
                identity=cast(ReachIdentity, mode),
                state=cast(Literal["ready", "connect", "reconnect"], state),
                connect_url=None if state == "ready" else url,
                tools=tools,
            )
        )
    return ConversationSourceList(items=items)
