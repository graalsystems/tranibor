# SPDX-License-Identifier: Apache-2.0
"""The export of an agent's definition as the platform enforces it (ADR 0249, S90-20).

One document (`kind: AgentExport`, validated by `agent-export.schema.json`), computed, never written. With
a project, its tools are read from `access_and_reach`, the function `GET …/access` and a run's tool listing
share: the export cannot say a run is offered what it would not be, nor leave out what it would. Without a
project, it says what the version declares and lists every component that depends on a project in
`unresolved`.

The autonomy level (ADR 0249 §3) is computed here, by `autonomy_of` alone, from the tools the document lists
and the workspace; the Markdown sheet (`sheet`) is rendered from the document itself, so the two faces never
disagree.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import wire

from .. import __version__
from ..db.models import Agent, AgentVersion, OrgPlugin, Project, User, WorkflowDef
from ..schemas import AgentSpec
from ..schemas.agents import (
    A2aRuntime,
    AgentAccess,
    AgentAccessTool,
    AgentReleasePolicy,
    HostedRuntime,
    PromptRuntime,
    VoiceRuntime,
)
from .agent_catalogue import DIVERGE, LEGACY, PREFIX
from .agent_reach import LEFT_OUT, ToolReach, access_and_reach
from .agents import digest as version_digest
from .broker import NOT_DECLARED, SEPARATOR, BrokerTool, approval_spec
from .definitions import project_config
from .network import project_effective_network

API_VERSION = "tranibor/v1"
KIND = "AgentExport"
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")

Reason = Literal[
    "forbidden_by_organisation",
    "forbidden_by_project",
    "not_named_by_version",
    "undeclared_by_plugin",
    "closed_by_drift",
    "not_opened_by_project",
]

#: The reasons `/access` gives for a tool it does not offer (S90-18), read as the contract's closed list.
#: Each sentence is matched by its start; anything else is what the project does not open, its sentence
#: kept as the `detail`.
_REASONS: tuple[tuple[str, Reason], ...] = (
    ("forbidden by the organisation", "forbidden_by_organisation"),
    ("forbidden by the project", "forbidden_by_project"),
    ("closed by a drift", "closed_by_drift"),
    ("the version does not name it", "not_named_by_version"),
    (LEFT_OUT, "not_named_by_version"),
    ("reserved to the project groups", "forbidden_by_organisation"),
    ("reserved for groups", "forbidden_by_organisation"),
    ("the organisation has no connector", "undeclared_by_plugin"),
    ("no such extension is installed", "undeclared_by_plugin"),
    ("not in the deployment catalogue", "undeclared_by_plugin"),
    ("no tool of the deployment catalogue", "undeclared_by_plugin"),
)


def reason_of(sentence: str) -> Reason:
    """The contract's reason for a tool `/access` refuses with this sentence (ADR 0249 §2)."""
    if NOT_DECLARED in sentence:
        return "undeclared_by_plugin"
    if sentence == "forbidden":
        return "forbidden_by_project"
    if sentence.startswith("denied by "):
        # A `deny` permission rule (ADR 0257): the organisation's ceiling, else the project or the agent.
        return "forbidden_by_organisation" if "(ceiling" in sentence else "forbidden_by_project"
    for start, reason in _REASONS:
        if sentence.startswith(start):
            return reason
    return "not_opened_by_project"


# ───────────────────────────── the autonomy level (ADR 0249 §3) ─────────────────────────────

LABELS = {0: "advisory", 1: "supervised", 2: "bounded", 3: "self_initiated"}


def autonomy_of(can: list[dict[str, Any]] | None, workspace: str | None) -> tuple[int | None, list[str]]:
    """The level, and the tools and settings that set it, from what the export lists (ADR 0249 §3).

    `can` is None when the tools are unresolved (no project): the level is then unknown. A tool whose
    access is `unknown` counts as a write. Level 3 is never computed: a run is always started by a
    workflow, a trigger, a schedule or a person."""
    if can is None:
        return None, ["the tools depend on a project: export it with one to compute the level"]
    writes = [t for t in can if t["access"] in {"write", "unknown"}]
    edits = workspace == "write"
    if not writes and not edits:
        return 0, ["no tool that writes is offered", f"the workspace is {workspace or 'none'}"]
    free = [t for t in writes if t["policy"] != "approval"]
    if not free and not edits:
        return 1, [f"`{t['name']}` needs a person for every call" for t in writes]
    reasons = [
        f"`{t['name']}` writes "
        + (
            "without a person unless its condition matches"
            if t["policy"] == "conditional"
            else "without a person"
        )
        for t in free
    ]
    if edits:
        reasons.append("the workspace is write: a run changes the files it works on")
    return 2, reasons


# ───────────────────────────── the document ─────────────────────────────


async def export_of(
    session: AsyncSession, agent: Agent, row: AgentVersion, project: Project | None
) -> dict[str, Any]:
    """The document for this version, resolved in `project` when one is given."""
    spec = AgentSpec.model_validate(row.spec)
    workspace = spec.effective_workspace()
    access: AgentAccess | None = None
    reach: ToolReach | None = None
    if project is not None:
        access, reach = await access_and_reach(session, agent, row.version, spec, project)

    unresolved: list[str] = []
    if access is None:
        unresolved = ["model", "tools", "knowledge", "runtime"]
        if spec.network.domains is None:
            unresolved.append("network")
    can = _can(access, reach, project) if access is not None else None
    level, reasons = autonomy_of(can, workspace)
    return {
        "apiVersion": API_VERSION,
        "kind": KIND,
        "exported_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "platform_version": __version__,
        "project": project.slug if project is not None else None,
        "unresolved": unresolved,
        "identity": await _identity(session, agent, row, spec),
        "purpose": {"description": agent.description or "", "instructions": spec.instructions},
        "model": _model(spec, access),
        "can": can if can is not None else [],
        "cannot": _cannot(access) if access is not None else [],
        "reads": {
            "knowledge": _knowledge(spec, access),
            "skills": [{"slug": s.slug, "version": s.version} for s in spec.skills],
            "memories": [
                {
                    "name": f"{m.scope}:{m.slug}",
                    "origin": "agent" if spec.memories is not None else "project",
                    "mode": m.mode,
                }
                for m in (
                    [] if isinstance(spec.runtime, A2aRuntime | VoiceRuntime) else spec.effective_memories()
                )
            ],
            "workspace": workspace,
            "network": await _network(session, spec, project, workspace),
        },
        "bounds": {
            "limits": {"max_turns": spec.limits.max_turns, "max_minutes": spec.limits.max_minutes},
            "budget": {
                "run_usd": spec.budget.run_usd,
                "daily_usd": spec.budget.daily_usd,
                "monthly_usd": spec.budget.monthly_usd,
            },
            "runtime": {
                "kind": spec.runtime.kind if spec.runtime is not None else "acp",
                "isolation": _isolation(spec) if project is not None else None,
            },
        },
        "release": _release(agent, spec),
        "autonomy": {
            "level": level,
            "label": LABELS[level] if level is not None else None,
            "reasons": reasons,
            "started_by": await _started_by(session, agent, project) if project is not None else [],
        },
    }


async def _identity(
    session: AsyncSession, agent: Agent, row: AgentVersion, spec: AgentSpec
) -> dict[str, Any]:
    owner = await session.get(User, agent.owner_id) if agent.owner_id else None
    return {
        "slug": agent.slug,
        "display_name": agent.display_name,
        "version": row.version,
        "digest": row.checksum if DIGEST.match(row.checksum or "") else version_digest(spec),
        "scope": agent.scope,
        "responsible": {"email": owner.email} if owner is not None else None,
        "may_stop": may_stop(agent.scope),
        "provenance": await _provenance(session, agent, row),
    }


def may_stop(scope: str) -> list[str]:
    """Who holds the right to stop an agent of this scope (ADR 0252 §5): the right that guards a status
    change, `Action.MANAGE` (`agent_governance._change`), computed, never declared."""
    if scope == "project":
        return ["org_admin", "project_owner"]
    if scope == "personal":
        return ["org_admin", "owner"]
    return ["org_admin"]


async def _provenance(session: AsyncSession, agent: Agent, row: AgentVersion) -> dict[str, Any]:
    """Where the agent comes from: a plugin (ADR 0093), with its content digest and source; a fork's
    upstream; else written in the organisation. A plugin agent's later versions keep its plugin origin."""
    author = row.created_by or ""
    if not author.startswith((PREFIX, LEGACY)):
        first = (
            await session.execute(
                select(AgentVersion.created_by)
                .where(AgentVersion.agent_id == agent.id)
                .order_by(AgentVersion.version)
                .limit(1)
            )
        ).scalar_one_or_none()
        author = first or ""
    if author.startswith((PREFIX, LEGACY)):
        ref = author.removesuffix(DIVERGE)
        found: dict[str, Any] = {"kind": "plugin", "ref": ref}
        plugin = ref.removeprefix(PREFIX).removeprefix(LEGACY).partition("/")[0].partition("@")[0]
        installed = (
            await session.execute(
                select(OrgPlugin).where(OrgPlugin.org_id == agent.org_id, OrgPlugin.name == plugin)
            )
        ).scalar_one_or_none()
        if installed is not None:
            if DIGEST.match(installed.digest or ""):
                found["plugin_digest"] = installed.digest
            found["source"] = installed.source
        return found
    if agent.forked_from_slug:
        return {"kind": "fork", "ref": f"{agent.forked_from_slug}@{agent.forked_from_version or 1}"}
    return {"kind": "authored"}


def _origin(origin: str, *, named: bool) -> str:
    """`/access`'s origin as the export's (`refused` is no origin: the item says why elsewhere)."""
    if origin == "refused":
        return "agent" if named else "project"
    return origin


def _model(spec: AgentSpec, access: AgentAccess | None) -> dict[str, Any]:
    if access is None:
        return {"requested": spec.model, "resolved": None, "origin": "agent" if spec.model else "unresolved"}
    return {
        "requested": spec.model,
        "resolved": access.model.resolved,
        "origin": _origin(access.model.origin, named=spec.model is not None),
    }


def _knowledge(spec: AgentSpec, access: AgentAccess | None) -> list[dict[str, Any]]:
    if access is None:
        return [{"name": k.slug, "origin": "agent", "mode": None} for k in spec.knowledge]
    return [
        {"name": k.name, "origin": k.origin, "mode": k.mode if k.mode in {"read", "write"} else None}
        for k in access.knowledge
        if k.origin != "refused"
    ]


# ───────────────────────────── what it can and cannot do ─────────────────────────────


def _can(access: AgentAccess, reach: ToolReach | None, project: Project | None) -> list[dict[str, Any]]:
    brokered = reach.brokered if reach is not None else {}
    extensions = reach.extensions if reach is not None else {}
    out: list[dict[str, Any]] = []
    for tool in access.tools:
        if tool.origin == "refused":
            continue
        if tool.source == "connector" and tool.name in brokered and project is not None:
            out.append(_connector_tool(tool, brokered[tool.name], project.slug))
        elif tool.source == "extension":
            out.append(_extension_tool(tool, extensions.get(tool.name)))
        else:
            # The frame's tools read the work item or propose to the platform (a finding, a fact, a question
            # to a person); the catalogue offers only read tools (`CatalogueTool.may_write`); the web reads.
            out.append({"name": tool.name, "source": tool.source, "origin": tool.origin, "access": "read",
                        "policy": "allowed"})  # fmt: skip
    return out


def _connector_tool(entry: AgentAccessTool, tool: BrokerTool, project_slug: str) -> dict[str, Any]:
    access = tool.operation.access if tool.operation.access in {"read", "write"} else "unknown"
    policy = "approval" if tool.needs_approval else "conditional" if tool.conditional else "allowed"
    approvers = None
    if policy != "allowed":
        spec = approval_spec(tool, project_slug)
        first = spec.approvers[0]
        approvers = {
            "role": first.role,
            "group": first.group,
            "min": first.min,
            "separation_of_duties": spec.separation_of_duties,
            "step_up_minutes": spec.step_up_minutes,
        }
    return {
        "name": entry.name,
        "source": "connector",
        "connector": tool.connector.name,
        "origin": _origin(entry.origin, named=True),
        "access": access,
        "effects": list(tool.operation.effects or []),
        "policy": policy,
        "approvers": approvers,
        "arguments": [{"level": c.level, "schema": c.schema} for c in tool.constraints],
        "approval_when": [
            {"level": c.level, "schema": c.schema, "inert": tool.needs_approval} for c in tool.conditions
        ],
    }


def _extension_tool(entry: AgentAccessTool, listed: tuple[str, dict[str, Any]] | None) -> dict[str, Any]:
    """An extension's tool (ADR 0122): `approval` proposes what a person decides; a tool that declares
    nothing and is not annotated read-only is `unknown`, which counts as a write (ADR 0249 §3)."""
    declared = wire.read_access(listed[1]) if listed is not None else None
    if entry.access == "approval":
        access, policy = "write", "approval"
    elif entry.access == "read":
        access, policy = "read", "allowed"
    else:
        access, policy = ("write" if declared == "write" else "unknown"), "allowed"
    return {
        "name": entry.name,
        "source": "extension",
        "origin": entry.origin,
        "access": access,
        "policy": policy,
    }


def _cannot(access: AgentAccess) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for tool in access.tools:
        if tool.origin != "refused" or tool.source == "frame":
            continue
        entry: dict[str, Any] = {"name": tool.name, "source": tool.source}
        if tool.source == "connector" and SEPARATOR in tool.name:
            entry["connector"] = tool.name.split(SEPARATOR, 1)[0]
        entry["reason"] = reason_of(tool.reason or "")
        if tool.reason:
            entry["detail"] = tool.reason
        out.append(entry)
    return out


# ───────────────────────────── reads, bounds, release, starters ─────────────────────────────


async def _network(
    session: AsyncSession, spec: AgentSpec, project: Project | None, workspace: str
) -> dict[str, Any]:
    if project is None:
        domains = sorted(spec.network.domains) if spec.network.domains is not None else None
        return {"domains": domains, "per_host_per_minute": spec.network.per_host_per_minute}
    effective, _ = await project_effective_network(
        session, project, spec.network, with_repo=workspace != "none"
    )
    reached = (set(effective.allow) | set(effective.implied)) - set(effective.deny)
    return {"domains": sorted(reached), "per_host_per_minute": effective.per_host_per_minute}


def _isolation(spec: AgentSpec) -> str:
    """How a run is isolated: a remote agent runs elsewhere; a prompt or voice agent is a model call the
    API makes; any other run is a container (an ACP or code runner, a hosted agent's own)."""
    if isinstance(spec.runtime, A2aRuntime):
        return "remote"
    if isinstance(spec.runtime, PromptRuntime | VoiceRuntime):
        return "process"
    if isinstance(spec.runtime, HostedRuntime):
        return "container"
    return "container"


def _release(agent: Agent, spec: AgentSpec) -> dict[str, Any]:
    policy = AgentReleasePolicy.model_validate(agent.release_policy or {})
    return {
        "on_publish": policy.on_publish,
        "gates": {
            "stable": policy.stable.model_dump(mode="json"),
            "candidate": policy.candidate.model_dump(mode="json"),
        },
        "evals": [{"name": case.name, "live": case.live} for case in spec.evals],
    }


async def _started_by(session: AsyncSession, agent: Agent, project: Project) -> list[dict[str, str]]:
    """What starts a run of the agent in the project: the active workflows that name it, the triggers and
    schedules that open a work item in one of them (one with no workflow: the project's only workflow),
    and the people who open a work item by hand."""
    documents = (
        await session.execute(
            select(WorkflowDef.name, WorkflowDef.json_doc).where(
                WorkflowDef.project_id == project.id, WorkflowDef.is_active.is_(True)
            )
        )
    ).all()
    naming = sorted(
        name
        for name, document in documents
        if any(
            isinstance(actor, dict) and str(actor.get("agent") or "").split("@")[0] == agent.slug
            for actor in ((document or {}).get("actors") or {}).values()
        )
    )
    if not naming:
        return []
    only = naming[0] if len(documents) == 1 else None
    config = project_config(project)
    starters = [{"kind": "workflow", "name": name} for name in naming]
    starters += [
        {"kind": "trigger", "name": t.name} for t in config.triggers if (t.workflow or only) in naming
    ]
    starters += [
        {"kind": "schedule", "name": s.name} for s in config.schedules if (s.workflow or only) in naming
    ]
    starters.append({"kind": "person", "name": "a member who opens a work item"})
    return starters


# ───────────────────────────── the Markdown sheet (ADR 0249 §4) ─────────────────────────────


def _cell(value: Any) -> str:
    text = (
        "—"
        if value in (None, "", [])
        else ", ".join(map(str, value))
        if isinstance(value, list)
        else str(value)
    )
    return text.replace("|", "\\|").replace("\n", " ")


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    if not rows:
        return ["None."]
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(":--" for _ in headers) + "|"]
    lines += ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]
    return lines


def _approvers(tool: dict[str, Any]) -> str:
    who = tool.get("approvers")
    if not who:
        return "—"
    group = f" in `{who['group']}`" if who.get("group") else ""
    duties = ", not the proposer" if who["separation_of_duties"] else ""
    return f"{who['min']} {who['role']}{group}{duties}, step-up {who['step_up_minutes']} min"


def _levelled(rules: list[dict[str, Any]]) -> str:
    return (
        "; ".join(
            f"{r['level']}{' (inert)' if r.get('inert') else ''}: `{_compact(r['schema'])}`" for r in rules
        )
        or "—"
    )


def _compact(schema: Any) -> str:
    import json

    return json.dumps(schema, sort_keys=True, separators=(",", ":")).replace("|", "\\|")


def sheet(document: dict[str, Any]) -> str:
    """The Markdown sheet, rendered from the document: the sections in the order of ADR 0249 §2, a table
    per tool source, the instructions in a fenced block."""
    identity = document["identity"]
    lines = [f"# {identity['display_name']} (`{identity['slug']}` v{identity['version']})", ""]
    project = document["project"]
    lines += [
        f"Exported {document['exported_at']} by Tranibor {document['platform_version']}, "
        + (f"resolved in the project `{project}`." if project else "for the version alone."),
    ]
    if document["unresolved"]:
        lines.append(f"Unresolved without a project: {', '.join(document['unresolved'])}.")
    responsible = identity["responsible"]["email"] if identity["responsible"] else "nobody"
    provenance = identity["provenance"]
    lines += [
        "",
        "## Identity",
        "",
        *_table(
            ["Field", "Value"],
            [
                ["Digest", f"`{identity['digest']}`"],
                ["Scope", identity["scope"]],
                ["Responsible person", responsible],
                ["May stop it", identity["may_stop"]],
                [
                    "Provenance",
                    " ".join(str(provenance.get(k)) for k in ("kind", "ref") if provenance.get(k)),
                ],
            ],
        ),
        "",
        "## Purpose",
        "",
        document["purpose"]["description"] or "No description.",
        "",
        "````text",
        document["purpose"]["instructions"],
        "````",
        "",
        "## Model",
        "",
        *_table(
            ["Requested", "Resolved", "Origin"],
            [[document["model"]["requested"], document["model"]["resolved"], document["model"]["origin"]]],
        ),
        "",
        "## What it can do",
    ]
    for source in ("connector", "extension", "catalogue", "web", "frame"):
        tools = [t for t in document["can"] if t["source"] == source]
        if not tools:
            continue
        lines += ["", f"### {source.capitalize()} tools", ""]
        lines += _table(
            [
                "Tool",
                "Access",
                "Effects",
                "Policy",
                "Approvers",
                "Argument constraints",
                "Approval conditions",
            ],
            [
                [
                    f"`{t['name']}`",
                    t["access"],
                    t.get("effects"),
                    t["policy"],
                    _approvers(t),
                    _levelled(t.get("arguments") or []),
                    _levelled(t.get("approval_when") or []),
                ]
                for t in tools
            ],
        )
    if not document["can"]:
        lines += [
            "",
            "Unresolved: export it with a project." if "tools" in document["unresolved"] else "None.",
        ]
    reads = document["reads"]
    network = reads["network"]
    bounds = document["bounds"]
    release = document["release"]
    autonomy = document["autonomy"]
    lines += [
        "",
        "## What it cannot do",
        "",
        *_table(
            ["Tool", "Source", "Reason", "Detail"],
            [[f"`{t['name']}`", t["source"], t["reason"], t.get("detail")] for t in document["cannot"]],
        ),
        "",
        "## What it reads and remembers",
        "",
        *_table(
            ["Item", "Value"],
            [
                ["Knowledge", [f"{k['name']} ({k['mode'] or 'read'})" for k in reads["knowledge"]]],
                ["Skills", [f"{s['slug']}@{s['version'] or 'latest'}" for s in reads["skills"]]],
                ["Memories", [f"{m['name']} ({m['mode']})" for m in reads["memories"]]],
                ["Workspace", reads["workspace"] or "unresolved"],
                ["Network", "unresolved" if network["domains"] is None else network["domains"] or "none"],
                ["Requests per host per minute", network["per_host_per_minute"]],
            ],
        ),
        "",
        "## Bounds",
        "",
        *_table(
            ["Bound", "Value"],
            [
                ["Turns", bounds["limits"]["max_turns"]],
                ["Minutes", bounds["limits"]["max_minutes"]],
                ["Budget per run (USD)", bounds["budget"]["run_usd"]],
                ["Budget per day (USD)", bounds["budget"]["daily_usd"]],
                ["Budget per month (USD), then suspended", bounds["budget"]["monthly_usd"]],
                ["Runtime", bounds["runtime"]["kind"]],
                ["Isolation", bounds["runtime"]["isolation"] or "unresolved"],
            ],
        ),
        "",
        "## How it reaches production",
        "",
        f"On publish: {release['on_publish']}.",
        "",
        *_table(["Eval case", "Live"], [[e["name"], "yes" if e["live"] else "no"] for e in release["evals"]]),
        "",
        "## Autonomy",
        "",
        (
            f"Level {autonomy['level']}, {autonomy['label']}."
            if autonomy["level"] is not None
            else "Level unknown: the tools are unresolved."
        ),
        "",
        *[f"- {reason}" for reason in autonomy["reasons"]],
        "",
        "Started by: "
        + (
            ", ".join(f"{s['kind']} `{s['name']}`" for s in autonomy["started_by"])
            or "nothing in this project"
        )
        + ". A run is never started by the agent itself.",
        "",
    ]
    return "\n".join(lines)
