# SPDX-License-Identifier: Apache-2.0
"""What an agent asked for, and *Add it to the agent* (S91-24, ADR 0256 §5, §7).

The requests come from the `capability` human requests of the runs of the agent, grouped by what was asked.
A proposal is a new version of the agent, identical to the latest plus the capability, made through the
one way a version is appended; nothing else in it changes, so the diff is the capability."""

from __future__ import annotations

from collections.abc import Iterable
from fnmatch import fnmatchcase
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.permissions import CapabilityRequest

from ..db.models import (
    ConnectorOperation,
    HumanRequest,
    Organization,
    OrgConnector,
    OrgEgressRule,
    Project,
    Run,
)
from ..schemas import AgentSpec
from ..schemas.agents import AgentToolGrant
from ..schemas.capability_requests import CapabilityAsked, Prerequisite
from .capabilities import CAPABILITY_KIND, _forbidden
from .catalogue_rights import connector_named, not_reserved
from .definitions import ceiling_of
from .egress import LIVE

#: The governed web tools an agent version can list.
_WEB = {"fetch", "search"}


class CannotAdd(ValueError):  # noqa: N818 - read as a refusal, not as an error type
    """The capability does not become a line of the version, and why."""


async def requests_of(session: AsyncSession, org_id: str, slug: str) -> list[HumanRequest]:
    rows = (
        (
            await session.execute(
                select(HumanRequest)
                .join(Project, Project.id == HumanRequest.project_id)
                .where(Project.org_id == org_id, HumanRequest.kind == CAPABILITY_KIND)
            )
        )
        .scalars()
        .all()
    )
    run_ids = {(row.payload or {}).get("run_id") for row in rows} - {None}
    if not run_ids:
        return []
    mine = set(
        (await session.execute(select(Run.id).where(Run.id.in_(run_ids), Run.agent_slug == slug)))
        .scalars()
        .all()
    )
    return [row for row in rows if (row.payload or {}).get("run_id") in mine]


def _key(row: HumanRequest) -> tuple[str, str]:
    payload = row.payload or {}
    return str(payload.get("kind")), str(payload.get("name"))


def _why(refused: list[HumanRequest]) -> str | None:
    return (refused[-1].decision or {}).get("reason")


def group(rows: list[HumanRequest]) -> list[CapabilityAsked]:
    """One entry per capability asked, the latest first."""
    groups: dict[tuple[str, str], list[HumanRequest]] = {}
    for row in sorted(rows, key=lambda r: r.requested_at):
        groups.setdefault(_key(row), []).append(row)
    out: list[CapabilityAsked] = []
    for (kind, name), items in groups.items():
        latest = items[-1]
        granted = [r for r in items if r.decided_at is not None and (r.decision or {}).get("approved")]
        pending = [r for r in items if r.decided_at is None]
        refused = [r for r in items if r.decided_at is not None and not (r.decision or {}).get("approved")]
        status = "granted" if granted else "pending" if pending else "refused"
        proposed = [int(v) for r in items if (v := (r.payload or {}).get("proposed_version")) is not None]
        payload = latest.payload or {}
        out.append(
            CapabilityAsked(
                kind=kind,
                name=name,
                arguments=payload.get("arguments"),
                status=status,
                runs=len({(r.payload or {}).get("run_id") for r in items}),
                reason=payload.get("reason"),
                refused_reason=(refused[-1].decision or {}).get("reason")
                if refused and not granted
                else None,
                decided_by=(granted[-1] if granted else refused[-1] if refused else latest).decided_by,
                first_asked=items[0].requested_at.isoformat(),
                last_asked=latest.requested_at.isoformat(),
                pending_request_id=pending[-1].id if pending and not granted else None,
                proposed_version=max(proposed) if proposed else None,
                can_propose=bool(granted) and not proposed and kind != "scope",
            )
        )
    return sorted(out, key=lambda c: c.last_asked, reverse=True)


def with_capability(spec: AgentSpec, kind: str, name: str, arguments: dict[str, Any] | None) -> AgentSpec:
    """The spec plus the one capability, or `CannotAdd` with the reason. The input is not changed."""
    data = spec.model_dump(mode="json")
    if kind == "host":
        domains = (data.get("network") or {}).get("domains")
        if domains is None:
            raise CannotAdd("this version follows its project's hosts: nothing to add to it")
        if name in domains:
            raise CannotAdd(f"`{name}` is already one of its hosts")
        data["network"]["domains"] = [*domains, name]
    elif kind == "tool" and name in _WEB:
        web = list((data.get("tools") or {}).get("web") or [])
        if name in web:
            raise CannotAdd(f"`{name}` is already one of its web tools")
        data.setdefault("tools", {"scripts": "off"})["web"] = [*web, name]
    elif kind == "tool" and "/" in name:
        server, _, tool = name.partition("/")
        _add_to_server(data, server, tool, None)
    elif kind == "tool":
        tools = data.get("tools") or {}
        for source in ("catalogue", "extensions"):
            if tools.get(source) is not None:
                if name in tools[source]:
                    raise CannotAdd(f"`{name}` is already in its `tools.{source}`")
                tools[source] = [*tools[source], name]
                data["tools"] = tools
                break
        else:
            raise CannotAdd(
                "this version leaves its tool sources to the project: nothing to add to it, "
                "or name them first"
            )
    elif kind == "operation":
        connector, _, operation = name.removeprefix("connector:").partition(".")
        _add_to_server(data, connector, operation, arguments)
    else:
        raise CannotAdd("a scope request changes the project's scope, not the agent's version")
    return AgentSpec.model_validate(data)


def _add_to_server(data: dict[str, Any], connector: str, tool: str, arguments: dict[str, Any] | None) -> None:
    for entry in data.get("mcp_servers") or []:
        if entry.get("connector") == connector:
            existing = [t if isinstance(t, str) else t["name"] for t in entry["tools"]]
            if tool in existing:
                raise CannotAdd(f"`{tool}` is already one of the tools it calls on `{connector}`")
            entry["tools"] = [
                *entry["tools"],
                AgentToolGrant(name=tool, arguments=arguments).model_dump(mode="json") if arguments else tool,
            ]
            return
    raise CannotAdd(f"this version does not use the connector `{connector}`: add the connector first")


def message_for(row: HumanRequest) -> str:
    payload = row.payload or {}
    reason = str(payload.get("reason") or "").strip().replace("\n", " ")[:200]
    return f"proposed by run {payload.get('run_id')} on request {row.id}: {reason}"


def ceiling_refusal(organisation: Organization, kind: str, name: str) -> str | None:
    """Why the ceiling forbids the capability, or `None`: a version may not widen it (ADR 0033 §2)."""
    ceiling = ceiling_of(organisation)
    if ceiling is None:
        return None
    if kind in {"host", "operation", "tool"}:
        try:
            request = CapabilityRequest(kind=kind, name=name, reason="proposal")
        except ValidationError:
            request = None
        if request is not None and (found := _forbidden(request, [("ceiling", ceiling.permissions)])):
            return f"the ceiling forbids it (`deny: {found[1]}`): no version may carry it"
    if kind == "host":
        if any(fnmatchcase(name, pattern) for pattern in ceiling.network.deny_domains):
            return "the ceiling's `network.deny_domains` lists this host: no version may carry it"
        allowed = ceiling.network.allow_domains
        if allowed is not None and not any(fnmatchcase(name, pattern) for pattern in allowed):
            return "the host is outside the ceiling's `network.allow_domains`: no version may carry it"
    return None


async def _policy_of(session: AsyncSession, instance: OrgConnector | None, operation: str) -> str | None:
    """The organisation's policy of an operation of an instance; `None` when there is no such operation."""
    if instance is None:
        return None
    return await session.scalar(
        select(ConnectorOperation.policy).where(
            ConnectorOperation.connector_id == instance.id, ConnectorOperation.name == operation
        )
    )


async def needs_of(
    session: AsyncSession, org_id: str, items: list[CapabilityAsked], asked_by: Iterable[HumanRequest] = ()
) -> None:
    """Fill `needs` of each host or operation not refused: the egress request or the operation's policy
    a person must also decide, which the version cannot carry (ADR 0256 §5). An operation is read in each
    project of `asked_by` that asked for it (ADR 0393); with none, at the organisation's own instance."""
    wanted = [i for i in items if i.kind in {"host", "operation"} and i.status != "refused"]
    if not wanted:
        return
    rules = (
        (
            await session.execute(
                select(OrgEgressRule).where(OrgEgressRule.org_id == org_id, OrgEgressRule.status.in_(LIVE))
            )
        )
        .scalars()
        .all()
    )
    for item in wanted:
        if item.kind == "host":
            live = [r for r in rules if fnmatchcase(item.name, r.host) or r.host == item.name]
            if any(r.status == "allowed" for r in live):
                continue
            state = "requested" if live else "closed"
            item.needs = [Prerequisite(kind="egress", target=item.name, state=state, link="/admin/egress")]
            continue
        connector, _, operation = item.name.removeprefix("connector:").partition(".")
        projects = {r.project_id for r in asked_by if _key(r) == (item.kind, item.name)}
        policies = []
        for project_id in sorted(projects):
            project = await session.get(Project, project_id)
            instance = await connector_named(session, project, connector) if project else None
            policies.append(await _policy_of(session, instance, operation))
        if not projects:
            unreserved = await session.scalar(
                select(OrgConnector).where(
                    OrgConnector.org_id == org_id, OrgConnector.name == connector, not_reserved()
                )
            )
            policies.append(await _policy_of(session, unreserved, operation))
        if any(policy is None or policy == "forbidden" for policy in policies):
            item.needs = [
                Prerequisite(kind="operation", target=item.name, state="closed", link="/integrations")
            ]
