# SPDX-License-Identifier: Apache-2.0
"""What an agent asked for, and *Add it to the agent* (S91-24, ADR 0256 §5, §7).

The requests come from the `capability` human requests of the runs of the agent, grouped by what was asked.
A proposal is a new version of the agent, identical to the latest plus the capability, made through the
one way a version is appended; nothing else in it changes, so the diff is the capability."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import HumanRequest, Project, Run
from ..schemas import AgentSpec
from ..schemas.agents import AgentToolGrant
from ..schemas.capability_requests import CapabilityAsked
from .capabilities import CAPABILITY_KIND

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
