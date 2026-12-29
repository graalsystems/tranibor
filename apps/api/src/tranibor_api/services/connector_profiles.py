# SPDX-License-Identifier: Apache-2.0
"""A remote MCP connector that implements a plugin's profile (ADR 0387).

An organisation's administrator says which installed profiles a `mcp` connector implements; nothing is taken
from what the server says of itself. The platform proves it on the operations the last discovery listed, with
the comparison a plugin's server is held to (ADR 0224 §2), and keeps the result on the connector
(`OrgConnector.profile_claims`), written again by every gesture that changes what was compared: the claim, a
discovery, an operation's rule, an install or upgrade of the plugin that declares the profile.

The claim carries the profile's FLOOR (`connectors.declared_operation`): a write of the profile is never read
as a read, `human_approval` is never lowered and the platform fills `platform_arguments`, whether the proof
holds or not, until an administrator takes the claim back. The core reads no profile's meaning (ADR 0181)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.plugins.profiles import PROFILE_NAME, conformance_problems, without_annotations

from ..db.models import ConnectorOperation, OrgConnector
from ..errors import unprocessable
from .plugin_files import installed_profiles

#: The most reasons kept and told for one claim.
MAX_PROBLEMS = 20


def claimable(instance: OrgConnector) -> bool:
    """A remote MCP server declared by its URL: a plugin's server says what it implements itself."""
    return instance.kind == "mcp" and instance.type == "mcp" and instance.plugin_server is None


async def _operations(session: AsyncSession, instance: OrgConnector) -> list[ConnectorOperation]:
    rows = await session.execute(
        select(ConnectorOperation).where(ConnectorOperation.connector_id == instance.id)
    )
    return list(rows.scalars())


def _as_listed(operation: ConnectorOperation) -> tuple[str, Any]:
    """The access and input schema the server LAST listed: a held definition (ADR 0254) before the one in
    force; else what an administrator said the operation does, else the server's own hint."""
    held = operation.pending_definition
    if held is not None:
        return str(held["access"]), held["definition"]["inputSchema"]
    said = operation.access if operation.access_set_by_person else operation.hinted_access
    return str(said or operation.access), operation.input_schema


def floor_of(document: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(tool["name"]): {
            "access": str(tool["access"]),
            "human_approval": bool(tool.get("human_approval")),
            "platform_arguments": sorted(tool.get("platform_arguments") or []),
        }
        for tool in document["tools"]
    }


def problems_of(
    name: str, document: Mapping[str, Any], connector: str, operations: Sequence[ConnectorOperation]
) -> list[str]:
    """Why the listed operations do not keep the profile `name`; empty when they do. Every tool of the
    profile must be listed. A platform argument must be an optional property of the server's input: the
    platform can hand it nothing else, and the call is checked before it is filled."""
    where = f"connector `{connector}`"
    floor = floor_of(document)
    listed: list[dict[str, Any]] = []
    extra: list[str] = []
    for operation in operations:
        held_to = floor.get(operation.name)
        if held_to is None:
            continue
        access, schema = _as_listed(operation)
        arguments = held_to["platform_arguments"]
        listed.append(
            {
                **held_to,
                "name": operation.name,
                "access": access,
                "input_schema": without_annotations(schema),
                "output_schema": without_annotations(operation.output_schema),
            }
        )
        body = schema or {}
        unfit = sorted(
            a
            for a in arguments
            if a not in (body.get("properties") or {}) or a in (body.get("required") or [])
        )
        if unfit:
            extra.append(
                f"{where}: `{operation.name}` of `{name}` must list {unfit} as optional arguments of its "
                "input: the platform fills them"
            )
    owner = name.partition("/")[0]
    found = conformance_problems(
        {"implements": [name], "operations": listed},
        where,
        plugin="",
        requires={owner},
        own={},
        foreign={name: document},
    )
    said = [p.replace(" is not declared", " is not listed by the last discovery") for p in found]
    return (said + extra)[:MAX_PROBLEMS]


async def claim(session: AsyncSession, instance: OrgConnector, names: Sequence[str]) -> None:
    """Replace what the connector is said to implement. A profile newly named is refused (422), with every
    reason, unless the operations listed keep it; one already claimed stays claimed, proven or not."""
    wanted = sorted(set(names))
    if wanted and not claimable(instance):
        raise unprocessable(
            f"`{instance.name}` is not a remote MCP server declared by its URL: it says what it implements "
            "by other means, or by none"
        )
    matches = {name: PROFILE_NAME.match(name) for name in wanted}
    documents = await installed_profiles(
        session, instance.org_id, {m.group(1) for m in matches.values() if m}
    )
    operations = await _operations(session, instance)
    before = dict(instance.profile_claims or {})
    refused: list[str] = []
    claims: dict[str, Any] = {}
    for name in wanted:
        document = documents.get(name)
        if document is None:
            if name not in before:
                refused.append(f"no installed plugin declares the profile `{name}`")
            else:
                claims[name] = before[name]
            continue
        problems = problems_of(name, document, instance.name, operations)
        if problems and name not in before:
            refused.extend(problems)
        claims[name] = {"floor": floor_of(document), "problems": problems}
    if refused:
        raise unprocessable(
            f"`{instance.name}` does not keep the profiles it was said to implement",
            [{"msg": problem} for problem in refused[:MAX_PROBLEMS]],
        )
    instance.profile_claims = claims
    _tighten(claims, operations)
    await session.flush()


async def reprove(session: AsyncSession, instance: OrgConnector) -> list[str]:
    """Judge every claim again on what is stored now; the profiles that stopped being implemented."""
    before = dict(instance.profile_claims or {})
    if not before:
        return []
    documents = await installed_profiles(session, instance.org_id, {n.partition("/")[0] for n in before})
    operations = await _operations(session, instance)
    claims: dict[str, Any] = {}
    for name, held in before.items():
        document = documents.get(name)
        if document is None:  # the floor stays: nothing is loosened by a profile that went away
            claims[name] = {**held, "problems": [f"no installed plugin declares the profile `{name}`"]}
        else:
            problems = problems_of(name, document, instance.name, operations)
            claims[name] = {"floor": floor_of(document), "problems": problems}
    instance.profile_claims = claims
    _tighten(claims, operations)
    await session.flush()
    return sorted(n for n, c in claims.items() if c["problems"] and not before[n]["problems"])


def _tighten(claims: Mapping[str, Any], operations: Sequence[ConnectorOperation]) -> None:
    """The floor written on the rows too: Ask and the automations read `access` there (ADR 0282, ADR 0356),
    and a rule left `allowed` would come back into force when the claim is taken back."""
    for operation in operations:
        held_to = [c["floor"][operation.name] for c in claims.values() if operation.name in c["floor"]]
        if any(f["access"] == "write" for f in held_to):
            operation.access = "write"
        if any(f["human_approval"] for f in held_to) and operation.policy == "allowed":
            operation.policy = "approval"


async def claiming(session: AsyncSession, org_id: str, plugin: str) -> list[OrgConnector]:
    """The organisation's connectors that claim a profile of `plugin`, by name."""
    rows = await session.execute(
        select(OrgConnector).where(OrgConnector.org_id == org_id).order_by(OrgConnector.name)
    )
    return [c for c in rows.scalars() if any(n.partition("/")[0] == plugin for n in (c.profile_claims or {}))]


async def upgrade_problems(
    session: AsyncSession, org_id: str, plugin: str, profiles: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """What an upgrade of `plugin` to these `profiles` would break of the connectors that keep one now."""
    problems: list[str] = []
    for instance in await claiming(session, org_id, plugin):
        operations = await _operations(session, instance)
        for name, held in sorted((instance.profile_claims or {}).items()):
            if name.partition("/")[0] != plugin or held["problems"]:
                continue
            document = profiles.get(name)
            if document is None:
                problems.append(f"connector `{instance.name}`: `{name}` is no longer declared")
            else:
                problems.extend(problems_of(name, document, instance.name, operations))
    return problems


__all__ = ["claim", "claimable", "claiming", "floor_of", "problems_of", "reprove", "upgrade_problems"]
