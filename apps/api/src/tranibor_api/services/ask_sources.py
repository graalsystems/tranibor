# SPDX-License-Identifier: Apache-2.0
"""The MCP servers an administrator opens to Ask, each member calling as themselves (S63-118, ADR 0277).

Ask declares no need and names no server (ADR 0236), so a discussion had no MCP tool at all. The platform
gives the house assistant one rule instead: an organisation administrator **opens** a connector to Ask
(`org_connectors.offered_to_ask`), and every discussion of the house assistant is then offered that
connector's read operations as `<connector>__<operation>`.

- Only reads the organisation's policy leaves `allowed`, and not restricted to project groups (a personal
  space has none): the broker's own filters, applied as everywhere else.
- Only connectors that call as the person: `user_consent` or `user_exchange`. There is never a fallback to the
  connector's own identity (ADR 0135).
- Opening a connector lifts its `selected_projects` availability for Ask's discussions, as the binding lift
  of S63-89 does (`conversation_needs`): a discussion runs in a personal space no administrator selects.
- At most `ask_source_tool_cap` tools a turn, taken round-robin across connectors, so one large server does
  not crowd the others out. What is left out is named on the administrator's page.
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
from ..schemas.ask_sources import AskConnector, AskConnectorList, AskLeftOut, NotOfferable, ReachIdentity
from ..secret_store import SecretStoreUnavailable, get_secret_store
from .broker import SEPARATOR, BrokerTool, tools_of_selection
from .catalogue_rights import CatalogueAction, decide
from .connected_accounts import CONNECTED, RECONNECT, connect_url, consent_settings
from .connected_accounts import account_state as consent_account_state
from .connector_persons import groups_of_user
from .connectors import human_floor
from .identity_exchange import USER_CONSENT, USER_EXCHANGE, refresh_secret_name, supports_identity
from .mcp_gateway import GATEWAY_TYPE, OUTPOST_TYPE
from .org_connector_access import may_use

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
    else `user_exchange` when it declares it with an audience, else None."""
    if connector.type in (OUTPOST_TYPE, GATEWAY_TYPE):
        return None  # a person's identity never goes through an outpost or the gateway (ADR 0135)
    if consent_settings(connector) is not None:
        return USER_CONSENT
    if supports_identity(connector, USER_EXCHANGE):
        return USER_EXCHANGE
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


def choose(operations: dict[str, list[str]], cap: int) -> Chosen:
    """Round-robin over the connectors (by name), each one's operations by name, until `cap` tools. A name the
    model APIs refuse and a reserved connector are left out first; the rest beyond the cap are `over_cap`."""
    queues: dict[str, list[str]] = {}
    left: dict[str, list[AskLeftOut]] = {}
    for connector in sorted(operations):
        queue: list[str] = []
        for operation in sorted(operations[connector]):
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
            .where(OrgConnector.org_id == org_id, OrgConnector.offered_to_ask.is_(True))
            .order_by(OrgConnector.name)
        )
    ).scalars()
    return [c for c in rows if not_offerable(c) is None]


def _is_read_allowed(connector: OrgConnector, operation: ConnectorOperation) -> bool:
    """The operations a discussion may call: a read, `allowed` by the organisation's policy (the plugin's
    floor included), open to every project (a personal space has no groups)."""
    return (
        operation.access != "write"
        and not operation.groups
        and human_floor(connector, operation.name, operation.policy) == "allowed"
    )


async def _org_reads(session: AsyncSession, connectors: list[OrgConnector]) -> dict[str, list[str]]:
    """connector name -> its read operations an organisation's policy lets Ask call."""
    if not connectors:
        return {}
    by_id = {c.id: c for c in connectors}
    rows = (
        await session.execute(
            select(ConnectorOperation).where(ConnectorOperation.connector_id.in_(list(by_id)))
        )
    ).scalars()
    found: dict[str, list[str]] = {c.name: [] for c in connectors}
    for operation in rows:
        connector = by_id[operation.connector_id]
        if _is_read_allowed(connector, operation):
            found[connector.name].append(operation.name)
    return found


async def reach_tools(
    session: AsyncSession, record: AgentSessionRecord, project: Project
) -> tuple[dict[str, BrokerTool], dict[str, str]]:
    """What a house-assistant turn is offered through the connectors opened to Ask: `<connector>__<operation>`
    tools, reads only, capped, and the identity each connector is called under (the person's). Empty for any
    other assistant."""
    if not await is_house(session, record):
        return {}, {}
    connectors = await _opened(session, project.org_id)
    if not connectors:
        return {}, {}
    names = [c.name for c in connectors]
    # The broker's own filters (the organisation's policy, the project's narrowing, the operation's groups);
    # `bound` lifts the `selected_projects` availability, as a binding does for a need (S63-89).
    # A connector restricted to groups (ADR 0279) is offered to the discussion of a member only.
    found = await tools_of_selection(
        session,
        {name: ["*"] for name in names},
        project,
        bound=frozenset(names),
        person=await groups_of_user(session, project.org_id, record.user_id),
    )
    reads = {n: t for n, t in found.items() if not t.is_write and not t.needs_approval}
    grouped: dict[str, list[str]] = {}
    for tool in reads.values():
        grouped.setdefault(tool.connector.name, []).append(tool.operation.name)
    chosen = choose(grouped, get_settings().ask_source_tool_cap)
    tools = {
        f"{connector}{SEPARATOR}{operation}": reads[f"{connector}{SEPARATOR}{operation}"]
        for connector, operations in chosen.operations.items()
        for operation in operations
    }
    identities = {
        c.name: mode
        for c in connectors
        if c.name in chosen.operations and (mode := reach_identity(c)) is not None
    }
    return tools, identities


def _title(connector: OrgConnector) -> str:
    title = (connector.server_info or {}).get("title")
    return str(title) if isinstance(title, str) and title else connector.name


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
                select(OrgConnector).where(OrgConnector.org_id == organisation.id).order_by(OrgConnector.name)
            )
        ).scalars()
    )
    offerable = [c for c in connectors if not_offerable(c) is None]
    reads = await _org_reads(session, offerable)
    cap = get_settings().ask_source_tool_cap
    # What every open connector gets of the cap; a closed one is offered nothing.
    opened = {c.name for c in offerable if c.offered_to_ask}
    now = choose({n: ops for n, ops in reads.items() if n in opened}, cap)
    items: list[AskConnector] = []
    for connector in connectors:
        reason = not_offerable(connector)
        offered = connector.offered_to_ask and reason is None
        items.append(
            AskConnector(
                name=connector.name,
                description=_description(connector),
                identity=None if reason else _identity_of(connector),
                not_offerable=cast(NotOfferable | None, reason),
                availability=connector.availability,
                offered=offered,
                read_operations=len(reads.get(connector.name, [])),
                offered_operations=len(now.operations.get(connector.name, [])) if offered else 0,
                left_out=now.left_out.get(connector.name, []) if offered else [],
                user_groups=list(connector.user_groups or []),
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
    session: AsyncSession, principal: Principal, organisation: Organization, name: str
) -> AskConnector:
    """Opens `name` to Ask (idempotent). It lifts the availability for Ask: the right to set it is needed."""
    _require_decider(principal, organisation)
    connector = await _connector(session, organisation, name)
    reason = not_offerable(connector)
    if reason is not None:
        raise ApiError(
            422,
            "Not offerable to Ask",
            f"`{name}` cannot be opened to Ask: {_WHY[reason]}",
            extra={"code": "not_offerable", "reason": reason},
        )
    if not connector.offered_to_ask:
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


async def person_sources(
    session: AsyncSession, user_id: str, organisation: Organization
) -> ConversationSourceList:
    """The sources a discussion of this person may use and where each stands: `ready`, or what to do."""
    person = await groups_of_user(session, organisation.id, user_id)
    # A source restricted to groups (ADR 0279) is not listed for a person outside them, as it is not offered.
    connectors = [c for c in await _opened(session, organisation.id) if may_use(c.user_groups, person)]
    reads = await _org_reads(session, connectors)
    chosen = choose(reads, get_settings().ask_source_tool_cap)
    items: list[ConversationSource] = []
    for connector in connectors:
        tools = len(chosen.operations.get(connector.name, []))
        mode = reach_identity(connector)
        if tools == 0 or mode is None:
            continue
        url = connect_url(organisation.slug, connector.name)
        if mode == USER_CONSENT:
            account = await consent_account_state(session, organisation.id, user_id, connector)
            state = "ready" if account == CONNECTED else "reconnect" if account == RECONNECT else "connect"
        else:
            state = "ready" if await _signed_in(session, organisation.id, user_id) else "connect"
        items.append(
            ConversationSource(
                connector=connector.name,
                title=_title(connector),
                identity=cast(ReachIdentity, mode),
                state=cast(Literal["ready", "connect", "reconnect"], state),
                connect_url=None if state == "ready" else url,
                tools=tools,
            )
        )
    return ConversationSourceList(items=items)
