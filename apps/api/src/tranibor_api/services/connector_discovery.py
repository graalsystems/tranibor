# SPDX-License-Identifier: Apache-2.0
"""What a server lists, applied to the organisation's operations, by hand or on a schedule (ADR 0034, 0254).

- **`apply_listing`** is the one place a listing changes the operations: a new tool is born closed, a tool
  whose definition drifted closes and its new definition is held for a person, a tool no longer listed goes,
  unless the listing was made as a person (ADR 0288) and the person did not ask for it to go
  (`remove_unlisted`, ADR 0288 §4). The route `POST …/connectors/{name}/discover` and the schedule both
  call it.
- **`tell_the_drift`** audits each drift `org.connector.drift` with the parts that changed, and writes an
  inbox item of kind `tool_drifted` to the responsible person (ADR 0252) and to each administrator of the
  organisation, on every agent one of whose versions grants the operation (ADR 0254 §5).
- **`discovery_loop`** is the API's: every `poll_s` it discovers again each MCP connector whose organisation's
  interval has passed (the deployment's `connector_discovery_interval_s`, which an organisation may lengthen
  in `settings["connector_discovery_interval_s"]`, never shorten), one connector at a time, under an advisory
  lock so that one replica discovers it. A connector at an outpost that is not active is skipped; a connector
  whose server answers a person only (`user_exchange`, `user_consent`) has no identity of its own to be
  discovered with and is skipped; a server that does not answer marks the connector in error and closes
  nothing, as a manual discovery does; a plugin's server that lacks its settings or is still starting says so
  instead (`plugin_server_health`).
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from fnmatch import fnmatchcase
from typing import Any, Final

from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..audit import record
from ..config import Settings, get_settings
from ..db.base import uuid7
from ..db.models import (
    Agent,
    AgentNotification,
    AgentVersion,
    ConnectorOperation,
    Membership,
    Organization,
    OrgConnector,
    Outpost,
)
from ..db.session import session_scope
from ..logging import get_logger
from ..rbac import SYSTEM, Principal
from ..schemas import ConnectorDiscovery
from . import connector_profiles
from .data_classes import declared_class_of
from .mcp_interfaces import interface_of

log = get_logger("tranibor.connector_discovery")

#: The organisation's own interval, in seconds; read only when longer than the deployment's.
ORG_SETTING: Final = "connector_discovery_interval_s"
#: The inbox item a drift writes (ADR 0254 §5).
TOOL_DRIFTED: Final = "tool_drifted"
#: The health a save's check gives a connector it cannot test (#626): its server answers a person only, or
#: is reached through an outpost. Neither is `ok` nor `error`; `last_error` says why.
NEEDS_PERSON: Final = "needs_person"
VIA_OUTPOST: Final = "via_outpost"
#: How often the loop looks for a connector due: a drift is found within the interval plus this.
POLL_S: Final = 60.0
#: SQLite (dev, tests) has no advisory lock: one in-process lock per connector stands in for it.
_LOCAL_LOCKS: dict[str, asyncio.Lock] = {}


@dataclass
class Listing:
    """What one listing changed: the diff the route answers, the tools a plugin does not declare, and each
    drifted operation with the parts of its definition that changed."""

    diff: ConnectorDiscovery = field(default_factory=ConnectorDiscovery)
    undeclared: list[str] = field(default_factory=list)
    #: Operations a discovery made AS A PERSON did not see and kept (ADR 0288); audited, not in the diff.
    kept: list[str] = field(default_factory=list)
    #: The person asked for what their listing does not show to go (ADR 0288 §4): audited as such.
    removed_on_request: bool = False
    drifts: dict[str, list[str]] = field(default_factory=dict)
    #: The claimed profiles this listing stopped the connector from implementing (ADR 0387).
    unimplemented: list[str] = field(default_factory=list)


# ───────────────────────────────── one listing ─────────────────────────────────


def hinted_effects_of(tool: Any) -> list[str]:
    """The effects a server's annotations suggest (ADR 0253 §3): `destructiveHint` and `openWorldHint`,
    each only when the server says true. `idempotentHint` names no effect the platform reads."""
    hinted = []
    if getattr(tool, "destructive", False):
        hinted.append("destructive")
    if getattr(tool, "open_world", False):
        hinted.append("external")
    return hinted


def declared_effects(declared: dict[str, Any] | None, name: str, hinted: list[str]) -> list[str]:
    """An operation's effects before a person sets them: a plugin's declaration, else the server's hint
    (a discovered tool is born `forbidden`, so the hint decides nothing until a person opens it)."""
    if declared is not None:
        return [str(effect) for effect in (declared.get(name) or {}).get("effects") or ()]
    return list(hinted)


def changed_parts(operation: ConnectorOperation) -> list[str]:
    """The parts of the definition in force that the held one changes (ADR 0254 §3): a key of the definition
    (`inputSchema`, `description`, `title`, `annotations`), `access`, `effects`. Empty when none is held."""
    held = operation.pending_definition
    if held is None:
        return []
    definition: dict[str, Any] = held["definition"]
    in_force = operation.definition or {
        "inputSchema": operation.input_schema or {},
        "description": operation.description or "",
    }
    changed = [part for part in in_force if in_force[part] != definition.get(part)]
    changed += [part for part in definition if part not in in_force and definition[part]]
    if held["access"] != operation.access:
        changed.append("access")
    if sorted(held.get("effects") or []) != sorted(operation.effects or []):
        changed.append("effects")
    return changed


def drifted(
    operation: ConnectorOperation,
    tool: Any,
    declared: dict[str, Any] | None,
    pinned: tuple[str, str, dict[str, Any]],
    access_kind: str,
) -> bool:
    """Whether an operation the server lists again drifted, closing it if it did.

    `pinned` is what the server lists now: the digest of its input schema, the digest of its whole
    definition, and the definition (ADR 0254 §1). A drift is the server's: its definition, or, for a row
    pinned before the whole definition was, its schema or its hint against the hint it gave before, never
    against what a person chose (ADR 0253 §4). A plugin's declared access is the plugin's: it drifts only
    when the row no longer holds it and no person raised it. The server's hints are refreshed either way.

    A drift closes the operation and HOLDS the new definition: the schema the broker checks and the
    description the model reads stay the former ones until a person reopens the operation naming the held
    digest (ADR 0254 §3). A definition already held is not a new drift; a server back to the definition in
    force drops what was held, and the operation stays closed until a person reopens it.
    """
    input_digest, digest, definition = pinned
    hinted_access, hinted_effects = ("read" if tool.read_only else "write"), hinted_effects_of(tool)
    if declared is None:
        hint_moved = (operation.hinted_access or operation.access) != hinted_access
    else:
        hint_moved = not operation.access_set_by_person and operation.access != access_kind
    operation.hinted_access, operation.hinted_effects = hinted_access, hinted_effects
    held = operation.pending_definition
    if held is not None and held.get("definition_digest") == digest:
        return False
    if operation.definition_digest is None:
        # Pinned before the whole definition (ADR 0254 §2): only what was pinned then can drift; the rest is
        # learnt, so an upgraded platform closes nothing at its first discovery.
        moved = operation.schema_digest != input_digest or hint_moved
    else:
        moved = operation.definition_digest != digest or (declared is not None and hint_moved)
    if not moved:
        if operation.definition_digest is None:
            operation.definition_digest, operation.definition = digest, definition
        operation.pending_definition = None
        return False
    operation.policy = "forbidden"
    operation.pending_definition = {
        "definition_digest": digest,
        "definition": definition,
        "access": access_kind,
        "effects": declared_effects(declared, tool.name, hinted_effects),
    }
    # What the organisation stated of its delivery was said of the operation that was: an idempotency key
    # the tool may no longer take, a doubt accepted for another write. Whoever opens it again says it again
    # (ADR 0149 §6).
    operation.platform_arguments, operation.in_doubt_accepted = None, False
    return True


async def apply_listing(
    session: AsyncSession,
    organisation: Organization,
    instance: OrgConnector,
    tools: Iterable[Any],
    told: Any,
    *,
    remove_unlisted: bool = False,
    initialized: Any = None,
) -> Listing:
    """Apply what the server listed to the connector's operations (ADR 0034): a NEW tool is born closed
    (`forbidden`), a tool whose definition DRIFTS is closed again with the new definition held, a tool the
    server no longer offers disappears, along with what the projects tightened on it, unless the listing was
    made as a person (a connector with no identity of its own): it is then one person's view, and what it
    lacks is kept and reported in `Listing.kept` (ADR 0288), unless the person asked for it to go
    (`remove_unlisted`, ADR 0288 §4: the route refuses it on a server that lists per person). The connector is
    `ok` and discovered now.

    The data class a server declares (S106-24) is refreshed on every discovery, `data_class_declared` only
    (the administrator's `data_class` is never touched): an operation's from the tool's `_meta`, the
    connector's from the `_meta` of `initialized` (the `initialize` result), else, when every listed tool
    declares one, the highest of them; with no declaration at all it goes back to none, with some tools
    silent it stays. A plugin server's descriptor wins over `_meta` for what it declares."""
    from tranibor_adapters.mcp import definition_digest, definition_of, schema_digest

    existing_ops = {
        op.name: op
        for op in (
            await session.execute(
                select(ConnectorOperation).where(ConnectorOperation.connector_id == instance.id)
            )
        ).scalars()
    }
    listing = Listing(removed_on_request=remove_unlisted)
    diff = listing.diff
    # A listing made as a person (the connector has no identity of its own) is that person's view only.
    as_a_person = not _discovered_by_its_own_identity(instance)
    declared = (instance.plugin_server or {}).get("operations")
    told_classes: list[str | None] = []
    for tool in tools:
        input_digest = schema_digest(tool.input_schema)
        definition = definition_of(tool)
        digest = definition_digest(definition)
        access_kind = "read" if tool.read_only else "write"
        # What the server says, kept apart: a suggestion that decides nothing once a person opened the
        # operation, and what a drift is judged against (ADR 0253 §3-4).
        hinted_access = access_kind
        hinted_effects = hinted_effects_of(tool)
        if declared is not None:
            # A plugin's server (ADR 0096): its `operations` are the floor. A tool it does not declare
            # is never added; a declared one keeps its declared access, whatever the server hints.
            if tool.name not in declared:
                listing.undeclared.append(tool.name)
                continue
            access_kind = str(declared[tool.name]["access"])
        # The class the server declares for this tool: its plugin's descriptor first, else its own `_meta`.
        tool_class = declared_class_of(getattr(tool, "meta", None))
        told_classes.append(tool_class)
        if declared is not None and declared[tool.name].get("data_class") is not None:
            tool_class = declared[tool.name]["data_class"]
        operation = existing_ops.pop(tool.name, None)
        # The interface the server announces for it (ADR 0353), refreshed like the class: it opens nothing.
        interface = interface_of(getattr(tool, "meta", None))
        if operation is not None:
            operation.data_class_declared = tool_class
            operation.interface = interface
        if operation is None:
            session.add(
                ConnectorOperation(
                    org_id=organisation.id,
                    connector_id=instance.id,
                    name=tool.name,
                    access=access_kind,
                    policy="forbidden",
                    groups=[],
                    schema_digest=input_digest,
                    input_schema=tool.input_schema,
                    output_schema=getattr(tool, "output_schema", None),
                    description=tool.description or None,
                    effects=declared_effects(declared, tool.name, hinted_effects),
                    hinted_access=hinted_access,
                    hinted_effects=hinted_effects,
                    definition_digest=digest,
                    definition=definition,
                    data_class_declared=tool_class,
                    interface=interface,
                )
            )
            diff.added.append(tool.name)
            continue
        # The declared output schema follows the server on every discovery: it bounds what the agent
        # reads (#755), it does not change what the tool does, so it does not close the operation.
        operation.output_schema = getattr(tool, "output_schema", None)
        if declared is not None and operation.schema_digest is None:
            operation.hinted_access, operation.hinted_effects = hinted_access, hinted_effects
            # A declared operation the server lists for the first time: its schema is learnt, not a
            # drift — the plugin's declaration opened it at its floor (ADR 0096).
            operation.schema_digest, operation.input_schema = input_digest, tool.input_schema
            operation.description = operation.description or tool.description or None
            operation.definition_digest, operation.definition = digest, definition
            diff.unchanged += 1
            continue
        if drifted(operation, tool, declared, (input_digest, digest, definition), access_kind):
            diff.changed.append(tool.name)
            listing.drifts[tool.name] = changed_parts(operation) or ["inputSchema"]
        else:
            diff.unchanged += 1
    for tool_name, operation in existing_ops.items():
        if declared is not None and tool_name in declared:
            continue  # declared by the plugin: kept even while the server does not list it
        if as_a_person and not remove_unlisted:
            # A server may list per person (ADR 0285): what this person's listing lacks is not gone for
            # everyone, so it stays, with its policy and the projects' tightenings (ADR 0288).
            listing.kept.append(tool_name)
            continue
        await session.delete(operation)
        diff.removed.append(tool_name)
    _declare_connector_class(instance, initialized, told_classes)
    now = utcnow()
    instance.status, instance.last_check_at, instance.last_error = "ok", now, None
    instance.discovered_at = now
    # What the server said of itself (its version, its description) follows its latest discovery.
    instance.server_info = told or instance.server_info
    await session.flush()
    listing.unimplemented = await connector_profiles.reprove(session, instance)
    return listing


def _declare_connector_class(instance: OrgConnector, initialized: Any, told: list[str | None]) -> None:
    """The class the connector's server declares: its plugin's descriptor, else the server-level `_meta`,
    else the highest of the tools' when every one declares, none when no tool does; unchanged when only some
    tools do (S106-24). Never the administrator's `data_class`."""
    from tranibor_core.data_classes import highest

    descriptor = (instance.plugin_server or {}).get("data_class")
    if descriptor is not None:
        instance.data_class_declared = descriptor
        return
    from_server = declared_class_of(initialized.get("_meta") if isinstance(initialized, dict) else None)
    if from_server is not None:
        instance.data_class_declared = from_server
    elif told and all(c is not None for c in told):
        instance.data_class_declared = highest(c for c in told if c is not None)
    elif not any(c is not None for c in told):
        instance.data_class_declared = None


async def record_listing(
    session: AsyncSession,
    actor: Principal,
    organisation: Organization,
    instance: OrgConnector,
    listing: Listing,
    *,
    scheduled: bool = False,
) -> None:
    """The discovery's audit line, then each drift told (`tell_the_drift`)."""
    await record(
        session,
        actor,
        "org.connector.discover",
        org_id=organisation.id,
        target_type="org_connector",
        target_id=instance.id,
        **listing.diff.model_dump(),
        **({"undeclared": listing.undeclared} if listing.undeclared else {}),
        **({"not_listed_for_the_person": listing.kept} if listing.kept else {}),
        **({"removed_on_request": True} if listing.removed_on_request else {}),
        **({"profiles_no_longer_implemented": listing.unimplemented} if listing.unimplemented else {}),
        **({"scheduled": True} if scheduled else {}),
    )
    await tell_the_drift(session, actor, organisation, instance, listing)


# ───────────────────────────────── a drift told ─────────────────────────────────


async def agents_granting(session: AsyncSession, org_id: str, connector: str, operation: str) -> list[Agent]:
    """The organisation's agents, retired ones aside, one of whose versions names the operation in its
    `mcp_servers` (a pattern that matches it, ADR 0127)."""
    from .broker import selection_of_spec

    rows = await session.execute(
        select(Agent, AgentVersion.spec)
        .join(AgentVersion, AgentVersion.agent_id == Agent.id)
        .where(Agent.org_id == org_id, Agent.lifecycle != "retired")
    )
    found: dict[str, Agent] = {}
    for agent, spec in rows.all():
        grants = selection_of_spec(spec).get(connector) or []
        if any(
            fnmatchcase(operation, str(g.get("name") or "") if isinstance(g, dict) else str(g))
            for g in grants
        ):
            found.setdefault(agent.id, agent)
    return sorted(found.values(), key=lambda agent: agent.slug)


async def _administrators(session: AsyncSession, org_id: str) -> list[str]:
    rows = await session.execute(
        select(Membership.user_id).where(
            Membership.org_id == org_id, Membership.role == "org_admin", Membership.project_id.is_(None)
        )
    )
    return sorted(set(rows.scalars()))


async def tell_the_drift(
    session: AsyncSession,
    actor: Principal,
    organisation: Organization,
    instance: OrgConnector,
    listing: Listing,
) -> int:
    """Each drift audited `org.connector.drift` with the parts that changed, and an inbox item `tool_drifted`
    for the responsible person and the administrators on each agent that grants the operation; whoever ran
    the discovery by hand is not told what they just saw. Returns how many items were written."""
    if not listing.drifts:
        return 0
    administrators = await _administrators(session, organisation.id)
    written = 0
    now = utcnow()
    for operation, parts in sorted(listing.drifts.items()):
        agents = await agents_granting(session, organisation.id, instance.name, operation)
        await record(
            session,
            actor,
            "org.connector.drift",
            org_id=organisation.id,
            target_type="org_connector",
            target_id=instance.id,
            connector=instance.name,
            operation=operation,
            changed=parts,
            agents=[agent.slug for agent in agents],
        )
        rows = []
        for agent in agents:
            people = {*administrators, *([agent.owner_id] if agent.owner_id else [])} - {actor.user_id}
            rows += [
                {
                    "id": uuid7(),
                    "org_id": organisation.id,
                    "user_id": user_id,
                    "agent_id": agent.id,
                    "related_agent_id": None,
                    "kind": TOOL_DRIFTED,
                    "actor": actor.email if actor.kind == "user" else None,
                    "detail": {
                        # `to` is the word the inbox shows beside the kind: which tool changed.
                        "to": f"{instance.name}/{operation}",
                        "connector": instance.name,
                        "operation": operation,
                        "changed": parts,
                    },
                    "created_at": now,
                    "updated_at": now,
                    "read_at": None,
                }
                for user_id in sorted(people)
            ]
        if rows:
            # A Core insert, as `agent_social.notify`'s: no `RETURNING`, which the recipient-only read
            # policies would refuse the writer.
            await session.execute(insert(AgentNotification), rows)
            written += len(rows)
    log.info(
        "connector.drift.told",
        org=organisation.slug,
        connector=instance.name,
        drifts=len(listing.drifts),
        items=written,
    )
    return written


# ───────────────────────────────── on a schedule ─────────────────────────────────


def interval_of(organisation: Organization, settings: Settings) -> int:
    """The organisation's interval in seconds: the deployment's, or the organisation's when it is longer;
    `0` when the deployment turned the schedule off."""
    deployment = settings.connector_discovery_interval_s
    if deployment <= 0:
        return 0
    own = (organisation.settings or {}).get(ORG_SETTING)
    return max(deployment, own) if isinstance(own, int) and not isinstance(own, bool) else deployment


def _due(instance: OrgConnector, interval: int, now: datetime) -> bool:
    if interval <= 0:
        return False
    last = instance.discovered_at
    if last is None:
        return True
    if last.tzinfo is None:  # SQLite gives back a naive time
        last = last.replace(tzinfo=now.tzinfo)
    return last <= now - timedelta(seconds=interval)


def _lock_number(connector_id: str) -> int:
    """A stable signed 64-bit number for `pg_try_advisory_xact_lock`, in this loop's own namespace."""
    raw = hashlib.sha256(f"connector-discovery:{connector_id}".encode()).digest()[:8]
    return int.from_bytes(raw, "big", signed=True)


def _discovered_by_its_own_identity(instance: OrgConnector) -> bool:
    """A connector whose server answers a person only has no identity the schedule could list it with."""
    from .identity_exchange import SERVICE, USER_CONSENT, USER_EXCHANGE, supports_identity

    if supports_identity(instance, SERVICE):
        return True
    return not (supports_identity(instance, USER_EXCHANGE) or supports_identity(instance, USER_CONSENT))


async def candidates(settings: Settings, now: datetime | None = None) -> list[str]:
    """The ids of the MCP connectors due, oldest discovery first."""
    now = now or utcnow()
    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(OrgConnector, Organization)
            .join(Organization, Organization.id == OrgConnector.org_id)
            .where(OrgConnector.kind == "mcp")
        )
        due = [
            (instance.discovered_at is not None, str(instance.discovered_at or ""), instance.id)
            for instance, organisation in rows.all()
            if _due(instance, interval_of(organisation, settings), now)
        ]
    return [connector_id for *_, connector_id in sorted(due)]


async def discover_due(settings: Settings | None = None, *, now: datetime | None = None) -> int:
    """One round: each connector due, discovered once across the replicas; how many were discovered."""
    settings = settings or get_settings()
    done = 0
    for connector_id in await candidates(settings, now):
        try:
            done += await discover_one(connector_id, settings, now=now)
        except Exception as error:  # one connector never stops the round
            log.warning("connector.discovery.failed", connector=connector_id, error=f"{type(error).__name__}")
    return done


async def discover_one(
    connector_id: str, settings: Settings, *, now: datetime | None = None, check: bool = False
) -> int:
    """Discover one connector if no other replica is at it and it is still due; `1` when its server was
    asked. `check` is the health check that follows a save (#626): due or not, and a connector the schedule
    cannot reach says so on itself (`needs_person`, `via_outpost`, or a reason) instead of staying silent."""
    if settings.is_sqlite:
        lock = _LOCAL_LOCKS.setdefault(connector_id, asyncio.Lock())
        if lock.locked():
            return 0
        async with lock:
            return await _discover_locked(connector_id, settings, now, check)
    return await _discover_locked(connector_id, settings, now, check)


def _not_tested(instance: OrgConnector, at: datetime, status: str | None, reason: str) -> None:
    """A health check that could not run says why on the connector; `status` moves only when it names a
    state of its own (`needs_person`, `via_outpost`), never to `ok` or `error` for a test that did not run."""
    if status is not None:
        instance.status = status
    instance.last_check_at, instance.last_error = at, reason


def _answered(instance: OrgConnector, at: datetime) -> int:
    """A health check answers whether the server answers, nothing more: the tools it listed are the next
    discovery's to add, so that a person's *Discover* still says what it found (#626)."""
    instance.status, instance.last_check_at, instance.last_error = "ok", at, None
    return 1


async def not_answered(
    session: AsyncSession, instance: OrgConnector, at: datetime, failure: Exception
) -> bool:
    """A discovery, by hand or by the schedule, whose server gave no usable answer: the connector is in
    error, or in the state of what its plugin's server waits for (S100-21), and nothing closes. True for the
    second. A server that is starting is due at once: the schedule asks it again at its next round."""
    from tranibor_core.redaction import redact

    from .plugin_server_health import what_it_waits_for
    from .plugin_servers import DEPLOYED

    waits = await what_it_waits_for(session, instance, failure)
    instance.status, instance.last_error = waits or ("error", redact(str(failure))[:1000])
    instance.last_check_at = at
    instance.discovered_at = None if instance.status == DEPLOYED else at
    return waits is not None


async def _listed(
    session: AsyncSession,
    organisation: Organization,
    instance: OrgConnector,
    tools: Any,
    told: Any,
    initialized: Any = None,
) -> int:
    """A discovery's listing: applied to the connector's operations and recorded, as the system's."""
    listing = await apply_listing(session, organisation, instance, tools, told, initialized=initialized)
    await record_listing(session, SYSTEM, organisation, instance, listing, scheduled=True)
    return 1


async def _discover_locked(
    connector_id: str, settings: Settings, now: datetime | None, check: bool = False
) -> int:
    import httpx
    from tranibor_adapters.mcp import McpError
    from tranibor_core.redaction import redact
    from tranibor_core.secrets import SecretNotFound

    from . import connector_view
    from .egress import egress_scope
    from .identity_exchange import IdentityUnavailable
    from .mcp_gateway import RouteRefusal, connector_client, route_of
    from .mcp_gateway_identity import CallIdentity
    from .platform_network import PlatformNetworkRefused, enforce_connector_call

    async with session_scope(orgs="*") as session:
        if not settings.is_sqlite:
            taken = await session.execute(
                text("SELECT pg_try_advisory_xact_lock(:n)"), {"n": _lock_number(connector_id)}
            )
            if not taken.scalar_one():
                return 0  # another replica is discovering it
        instance = await session.get(OrgConnector, connector_id)
        organisation = await session.get(Organization, instance.org_id) if instance is not None else None
        # Read again under the lock: a replica that held it a moment ago has discovered it.
        if (
            instance is None
            or organisation is None
            or (not check and not _due(instance, interval_of(organisation, settings), now or utcnow()))
        ):
            return 0
        attempted = utcnow()
        if check and instance.outpost_id is not None:
            # Its server is reached from inside the organisation's network, by an outpost: the platform
            # cannot test it from here, and says so rather than call it `ok` or `error`.
            _not_tested(instance, attempted, VIA_OUTPOST, "reached through an outpost: not tested from here")
            return 0
        if instance.outpost_id is not None:
            outpost = await session.get(Outpost, instance.outpost_id)
            if outpost is None or outpost.status != "active":
                instance.discovered_at = attempted
                log.info("connector.discovery.skipped", connector=instance.name, reason="outpost not active")
                return 0
        if not _discovered_by_its_own_identity(instance):
            instance.discovered_at = attempted
            if check:
                _not_tested(
                    instance, attempted, NEEDS_PERSON, "answers a person only: tested at a person's sign-in"
                )
            log.info("connector.discovery.skipped", connector=instance.name, reason="answers a person only")
            return 0

        async def identity() -> CallIdentity:
            return CallIdentity(
                org=organisation.slug,
                org_id=organisation.id,
                subject="system:discovery",
                purpose="discovery",
                initiator="system:discovery",
                connector=instance.name,
                server=(instance.config or {}).get("server"),
            )

        try:
            route = await route_of(session, instance)
            await enforce_connector_call(session, instance, polite=False, host=route.host)
            client: Any = await connector_client(session, instance, identity)
            list_tools_fn = getattr(client, "list_tools", None)
            if list_tools_fn is None:
                instance.discovered_at = attempted
                if check:
                    _not_tested(
                        instance, attempted, None, "its type declares its operations: nothing to test"
                    )
                return 0  # its type declares its operations
            async with egress_scope(session, organisation, "api", f"org-connector:{instance.name}"):
                tools = await list_tools_fn()
            told = connector_view.server_info_of(getattr(client, "server", None))
            initialized = getattr(client, "server", None)
        except (*RouteRefusal, PlatformNetworkRefused, IdentityUnavailable) as refused:
            # The route, the network or the identity refused: the connector is fine, its way is not.
            instance.discovered_at = attempted
            if check:
                _not_tested(instance, attempted, None, redact(str(refused))[:500])
            log.info("connector.discovery.refused", connector=instance.name, reason=str(refused)[:200])
            return 0
        except (McpError, SecretNotFound, httpx.HTTPError) as failure:
            await not_answered(session, instance, attempted, failure)
            log.warning("connector.discovery.unanswered", connector=instance.name, status=instance.status)
            return 1
        return (
            _answered(instance, attempted)
            if check
            else await _listed(session, organisation, instance, tools, told, initialized)
        )


async def discovery_loop(settings: Settings, poll_s: float = POLL_S) -> None:
    """Discover the connectors due every `poll_s` seconds; nothing when the deployment turned it off. A failed
    round is logged and the next one runs."""
    if settings.connector_discovery_interval_s <= 0:
        return
    while True:
        try:
            await discover_due(settings)
        except Exception as error:  # a background loop outlives one bad round
            log.warning("connector.discovery.round_failed", error=f"{type(error).__name__}: {error}"[:200])
        await asyncio.sleep(poll_s)


__all__ = [
    "NEEDS_PERSON",
    "ORG_SETTING",
    "TOOL_DRIFTED",
    "VIA_OUTPOST",
    "Listing",
    "agents_granting",
    "apply_listing",
    "changed_parts",
    "declared_effects",
    "discover_due",
    "discover_one",
    "discovery_loop",
    "drifted",
    "hinted_effects_of",
    "interval_of",
    "record_listing",
    "tell_the_drift",
]
