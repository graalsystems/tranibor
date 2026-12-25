# SPDX-License-Identifier: Apache-2.0
"""What a person needs to build their own workflow without an administrator beside them (S100-08, ADR 0311).

`browse_library` finds what a step can use (the agents, the MCP servers of the catalogue, the installed
plugins and those on offer); `list_connectors` says which connectors a project may call, by operation, and
`set_project_connector` turns one on; `save_agent` writes a project's own agent; `request_mcp_server` asks an
administrator for a server the organisation lacks; `update_project`, `deactivate_workflow` and
`archive_project` tidy up.

As in `setup_tools`, each calls the very function the REST API serves, as the person: the rights, the
refusals and the audit rows are the route's.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from ..config import get_settings
from ..db.models import Agent, AgentVersion
from ..rbac import Permission
from .route_calls import body_of, call_route
from .setup_tools import _project_route_context, _refused, _url

if TYPE_CHECKING:
    from .tools import Context, Tool

BROWSE_LIBRARY = "browse_library"
LIST_CONNECTORS = "list_connectors"
SET_PROJECT_CONNECTOR = "set_project_connector"
SAVE_AGENT = "save_agent"
REQUEST_MCP_SERVER = "request_mcp_server"
UPDATE_PROJECT = "update_project"
DEACTIVATE_WORKFLOW = "deactivate_workflow"
ARCHIVE_PROJECT = "archive_project"
#: What a listing shows of one kind; the rest is counted, and a `query` narrows it.
SHOWN = 25
#: The operations read of a project's connectors.
OPERATIONS_READ = 200


def _router(name: str) -> Any:
    from .admin_tools import _routes

    return _routes(name)


def _page(limit: int) -> Any:
    from ..deps import Page

    return Page(limit=limit)


def _organisation(ctx: Context, arguments: dict[str, Any]) -> str:
    """The organisation asked about: the door's, the argument, or the only one the person belongs to."""
    principal = ctx.caller.principal
    mine = sorted(set(principal.org_roles) | {key.split("/", 1)[0] for key in principal.project_roles})
    if ctx.org is not None:
        mine = [org for org in mine if org == ctx.org]
    asked = arguments.get("organisation")
    if asked:
        if asked not in mine:
            raise _refused(f"organisation `{asked}` not found")
        return str(asked)
    if len(mine) != 1:
        raise _refused(
            "argument `organisation` missing: name one of " + ", ".join(f"`{org}`" for org in mine)
            if mine
            else "you belong to no organisation"
        )
    return mine[0]


# ───────────────────────── the library ─────────────────────────


async def _agents(ctx: Context, org: str, query: str | None) -> tuple[list[dict[str, Any]], int]:
    """The agents the person sees in the organisation, then those the catalogue offers and it lacks."""
    registry, catalogue = _router("agents_registry"), _router("agents_catalogue")
    principal = ctx.caller.principal
    present = await call_route(
        ctx,
        lambda: registry.list_agents(org, ctx.session, principal, _page(SHOWN), retired=False, q=query),
    )
    offered = await call_route(
        ctx,
        lambda: catalogue.list_agent_catalogue(
            org, ctx.session, principal, get_settings(), _page(SHOWN), q=query, kind="internal"
        ),
    )
    found = [
        {
            "name": a.slug,
            "title": a.display_name,
            "description": a.description,
            "available": a.lifecycle == "active" and a.status == "active",
            "scope": a.scope,
            "project": a.project,
            "use_it": f"agent: {a.slug}",
        }
        for a in present.items
        if a.kind != "external"
    ]
    names = {a["name"] for a in found}
    found += [
        {
            "name": e.slug,
            "title": e.display_name,
            "description": e.summary,
            "available": True,
            "scope": "catalogue",
            "project": None,
            "use_it": f"agent: {e.slug} (saving a workflow that names it installs it)",
        }
        for e in offered.items
        if not e.installed and not e.own_agent and e.slug not in names
    ]
    return found[:SHOWN], len(found)


async def _mcp_servers(ctx: Context, org: str, query: str | None) -> tuple[list[dict[str, Any]], int]:
    router = _router("mcp_catalogue")
    listed = await call_route(
        ctx, lambda: router.list_mcp_catalogue(org, ctx.session, ctx.caller.principal, q=query)
    )
    return [
        {
            "name": e.id,
            "title": e.title,
            "description": e.description,
            "available": bool(e.installed_as),
            "installed_as": list(e.installed_as),
            "use_it": (
                f"connector: {e.installed_as[0]}"
                if e.installed_as
                else f"not installed: ask for it with {REQUEST_MCP_SERVER}, `entry_id: {e.id}`"
            ),
        }
        for e in listed.entries[:SHOWN]
    ], len(listed.entries)


async def _plugins(ctx: Context, org: str, query: str | None) -> tuple[list[dict[str, Any]], int]:
    router = _router("plugins")
    listed = await call_route(
        ctx, lambda: router.list_plugins(org, ctx.session, ctx.caller.principal, get_settings())
    )
    offers = _router("plugin_sources")
    offered = await call_route(
        ctx, lambda: offers.list_plugin_sources(org, ctx.session, ctx.caller.principal)
    )
    found = [
        {
            "name": p.name,
            "title": p.name,
            "description": p.description,
            "available": True,
            "version": p.version,
        }
        for p in listed.items
    ]
    names = {p["name"] for p in found}
    for entry in (e for source in offered.sources for e in source.plugins):
        if entry.name in names or not any(v.admissible for v in entry.versions):
            continue
        names.add(entry.name)
        found.append(
            {
                "name": entry.name,
                "title": entry.name,
                "description": entry.description,
                "available": False,
                "use_it": f"not installed: ask for it with {REQUEST_MCP_SERVER}, `plugin: {entry.name}`",
            }
        )
    needle = (query or "").casefold()
    kept = [p for p in found if needle in f"{p['name']} {p['description'] or ''}".casefold()]
    return kept[:SHOWN], len(kept)


_KINDS: dict[str, Callable[[Any, str, str | None], Awaitable[tuple[list[dict[str, Any]], int]]]] = {
    "agents": _agents,
    "mcp_servers": _mcp_servers,
    "plugins": _plugins,
}


async def _browse_library(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    kind = arguments.get("kind")
    if kind not in _KINDS:
        raise _refused(f"argument `kind` must be one of {', '.join(f'`{k}`' for k in _KINDS)}")
    query = str(arguments.get("query") or "").strip() or None
    org = _organisation(ctx, arguments)
    found, total = await _KINDS[kind](ctx, org, query)
    lines = [
        f"{e['name']}: {e['title']}"
        + ("" if e["available"] else " (not available yet)")
        + (f" — {str(e['description'])[:160]}" if e.get("description") else "")
        + (f" [{e['use_it']}]" if e.get("use_it") else "")
        for e in found
    ]
    text = f"{total} {kind.replace('_', ' ')} in {org}" + (f" matching “{query}”" if query else "")
    text += (f", the first {len(found)}" if total > len(found) else "") + ":\n"
    return text + "\n".join(f"- {line}" for line in lines), {
        "organisation": org,
        "kind": kind,
        "found": found,
        "total": total,
    }


async def _request_mcp_server(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    from ..schemas.mcp_requests import McpRequestCreate

    org = _organisation(ctx, arguments)
    keys = ("entry_id", "url", "plugin", "reason")
    body = body_of(McpRequestCreate, {k: arguments[k] for k in keys if arguments.get(k)})
    router = _router("mcp_requests")
    asked = await call_route(
        ctx, lambda: router.request_mcp_server(org, body, ctx.session, ctx.caller.principal)
    )
    return (
        f"Request for {asked.title} is `{asked.status}` in {org}: an administrator reads it in their inbox. "
        "Nothing is installed until they approve it.",
        asked.model_dump(mode="json", exclude_none=True),
    )


# ───────────────────────── a project's connectors ─────────────────────────


async def _list_connectors(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    project_ctx = await _project_route_context(ctx, arguments)
    router = _router("org_connectors")
    query = str(arguments.get("query") or "").strip() or None
    listed = await call_route(
        ctx, lambda: router.list_project_org_connectors(project_ctx, ctx.session, _page(SHOWN), q=query)
    )
    opened = await call_route(
        ctx, lambda: router.list_project_operations(project_ctx, ctx.session, _page(OPERATIONS_READ))
    )
    operations: dict[str, list[dict[str, Any]]] = {}
    for o in opened.items:
        operations.setdefault(o.connector, []).append(
            {
                "operation": o.operation,
                "access": o.access,
                "policy": o.effective_policy,
                "description": o.description,
            }
        )
    connectors = [
        {
            "connector": c.name,
            "kind": c.kind,
            "type": c.type,
            "enabled": c.enabled,
            "you_may_switch_it": c.can_toggle,
            "why_not": c.cannot_reason,
            "operations": operations.get(c.name, []) if c.enabled else [],
        }
        for c in listed.items
    ]
    where = f"{project_ctx.org_slug}:{project_ctx.slug}"
    lines = [
        f"{c['connector']} ({c['type']}): "
        + (
            "on; "
            + (", ".join(f"{o['operation']} ({o['policy']})" for o in c["operations"]) or "no operation")
            if c["enabled"]
            else "off for this project"
            + (f", you may turn it on with {SET_PROJECT_CONNECTOR}" if c["you_may_switch_it"] else "")
        )
        for c in connectors
    ]
    more = bool(listed.meta.next_cursor or opened.meta.next_cursor)
    text = (
        f"{len(connectors)} connector(s) of the organisation, as {where} sees them"
        + (" (more exist: narrow with `query`)" if more else "")
        + ":\n"
        + "\n".join(f"- {line}" for line in lines)
    )
    return text, {"project": where, "connectors": connectors, "truncated": more}


async def _set_project_connector(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    project_ctx = await _project_route_context(ctx, arguments)
    connector, enabled = arguments.get("connector"), arguments.get("enabled")
    if not isinstance(connector, str) or not connector or not isinstance(enabled, bool):
        raise _refused("give `connector` (its name in list_connectors) and `enabled` (true or false)")
    router = _router("org_connectors")
    route = router.enable_org_connector if enabled else router.disable_org_connector
    await call_route(ctx, lambda: route(project_ctx, connector, ctx.session))
    where = f"{project_ctx.org_slug}:{project_ctx.slug}"
    return (
        f"The connector `{connector}` is {'on' if enabled else 'off'} for {where}.",
        {"project": where, "connector": connector, "enabled": enabled},
    )


# ───────────────────────── a project's agent ─────────────────────────

#: The keys of a version `save_agent` takes by name; the rest goes through `spec`.
_SPEC_KEYS = ("instructions", "model", "effort", "workspace", "language")


async def _save_agent(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    from ..schemas.agents import AgentCreate, AgentSpec

    project_ctx = await _project_route_context(ctx, arguments)
    principal, org = ctx.caller.principal, project_ctx.org_slug
    slug = arguments.get("slug")
    if not isinstance(slug, str) or not slug:
        raise _refused("argument `slug` missing: the name a workflow's actor gives the agent")
    extra = arguments.get("spec") or {}
    if not isinstance(extra, dict):
        raise _refused("argument `spec` must be an object: the version's other keys")
    given = {**extra, **{key: arguments[key] for key in _SPEC_KEYS if arguments.get(key) is not None}}
    existing = (
        await ctx.session.execute(
            select(Agent).where(
                Agent.org_id == project_ctx.project.org_id,
                Agent.slug == slug,
                Agent.scope == "project",
                Agent.project_id == project_ctx.id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        if not given.get("instructions"):
            raise _refused("argument `instructions` missing: what the agent does, and how")
        body = body_of(
            AgentCreate,
            {
                "slug": slug,
                "display_name": arguments.get("display_name") or slug.replace("-", " ").capitalize(),
                "description": arguments.get("description"),
                "scope": "project",
                "project": project_ctx.slug,
                "spec": given,
            },
        )
        registry = _router("agents_registry")
        created = await call_route(ctx, lambda: registry.create_agent(org, body, ctx.session, principal))
        version = created.latest_version
    else:
        # The next version starts from the last one: what is not given is kept.
        last = (
            await ctx.session.execute(
                select(AgentVersion.spec)
                .where(AgentVersion.agent_id == existing.id)
                .order_by(AgentVersion.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        spec = body_of(AgentSpec, {**(last or {}), **given})
        versions = _router("agents_versions")
        published = await call_route(
            ctx, lambda: versions.publish_version(org, slug, spec, ctx.session, principal)
        )
        version = published.version
    link = f"{ctx.console}/agents/{slug}"
    return (
        f"Agent `{slug}` v{version} saved in {org}:{project_ctx.slug}. A workflow of this project uses it "
        f"with `agent: {slug}` on an actor. Console: {link}",
        {"agent": slug, "version": version, "created": existing is None, "console_url": link},
    )


# ───────────────────────── the project and its workflows ─────────────────────────


async def _update_project(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    from ..schemas import ProjectUpdate

    project_ctx = await _project_route_context(ctx, arguments)
    fields = {k: arguments[k] for k in ("name", "assistant_notes") if arguments.get(k) is not None}
    if not fields or not str(fields.get("name", "x")).strip():
        raise _refused("give a `name`, or `assistant_notes`: nothing else is changed here")
    body = body_of(ProjectUpdate, fields)
    router = _router("projects")
    dto = await call_route(ctx, lambda: router.update_project(project_ctx, body, ctx.session))
    link = _url(ctx, project_ctx.slug)
    return (
        f"Project {project_ctx.org_slug}:{project_ctx.slug} updated: it is named “{dto.name}”. Its slug, and "
        f"so its address, does not change. Console: {link}",
        {"project": f"{project_ctx.org_slug}:{project_ctx.slug}", "name": dto.name, "console_url": link},
    )


async def _deactivate_workflow(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    project_ctx = await _project_route_context(ctx, arguments)
    name = arguments.get("name")
    if not isinstance(name, str) or not name:
        raise _refused("argument `name` missing: the workflow to retire")
    router = _router("workflows")
    await call_route(ctx, lambda: router.deactivate_workflow(name, project_ctx, ctx.session))
    return (
        f"Workflow `{name}` of {project_ctx.org_slug}:{project_ctx.slug} receives no more work items; those "
        "already in it finish on their version. Saving it again brings it back.",
        {"workflow": name, "active": False},
    )


async def _archive_project(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    project_ctx = await _project_route_context(ctx, arguments)
    if arguments.get("confirm") != project_ctx.slug:
        raise _refused(f"repeat the project's slug in `confirm` to archive it: `{project_ctx.slug}`")
    router = _router("projects")
    await call_route(ctx, lambda: router.delete_project(project_ctx, ctx.session))
    slug = f"{project_ctx.org_slug}:{project_ctx.slug}"
    return (
        f"Project {slug} is archived: it receives no more work items and leaves the lists, its history stays "
        "readable. Only an administrator erases it.",
        {"project": slug, "status": "archived"},
    )


def builder_tools(ctx: Context) -> list[Tool]:
    """The tools, as announced for THIS context."""
    from .tools import Tool, project_schema

    project = project_schema(ctx)
    required = ["project"] if project else []
    organisation = {
        "organisation": {"type": "string", "description": "The organisation's slug; left out, your only one."}
    }

    def schema(properties: dict[str, Any], needed: list[str]) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": properties,
            "required": needed,
            "additionalProperties": False,
        }

    return [
        Tool(
            BROWSE_LIBRARY,
            "Search what a workflow can use",
            "Search the organisation's library: `agents` (those you may use and those the catalogue offers), "
            "`mcp_servers` (the catalogue of servers, and which are installed as connectors) or `plugins` "
            "(installed, and those the sources offer). Each entry says whether it is available and "
            "how a workflow names it. Search before writing an agent or saying something is missing.",
            schema(
                {
                    **organisation,
                    "kind": {"type": "string", "enum": list(_KINDS)},
                    "query": {"type": "string", "maxLength": 200},
                },
                ["kind"],
            ),
            False,
            _browse_library,
        ),
        Tool(
            LIST_CONNECTORS,
            "List a project's connectors",
            "The organisation's connectors as a project sees them: on or off, whether you may switch them, "
            "and each operation open to it with its policy (allowed, approval, forbidden). Read it before "
            "writing a workflow's `connector.call`.",
            schema({**project, "query": {"type": "string", "maxLength": 200}}, required),
            False,
            _list_connectors,
        ),
        Tool(
            SET_PROJECT_CONNECTOR,
            "Turn a connector on or off for a project",
            "Turn an organisation connector on or off for one project. The organisation's policy on each "
            "operation still applies. Refused for a connector that is on for every project. Needs to own the "
            "project.",
            schema(
                {
                    **project,
                    "connector": {"type": "string", "minLength": 1, "maxLength": 64},
                    "enabled": {"type": "boolean"},
                },
                [*required, "connector", "enabled"],
            ),
            True,
            _set_project_connector,
            needs=Permission.PROJECT_WRITE,
        ),
        Tool(
            SAVE_AGENT,
            "Save a project's agent",
            "Write an agent of the project, or the next version of one: its `instructions`, and if needed "
            "its `model`, `effort`, `language` and `workspace` (`none`: it touches no repository). "
            "On an agent that exists, what you leave out is kept. A workflow of the project then names it "
            "with `agent: <slug>`. Needs to own the project.",
            schema(
                {
                    **project,
                    "slug": {"type": "string", "minLength": 1, "maxLength": 64},
                    "display_name": {"type": "string", "maxLength": 200},
                    "description": {"type": "string", "maxLength": 2000},
                    "instructions": {"type": "string", "maxLength": 65_536},
                    "model": {"type": "string", "description": "`profile:<name>` or a model id."},
                    "effort": {"type": "string", "enum": ["auto", "low", "medium", "high", "max"]},
                    "workspace": {"type": "string", "enum": ["none", "read", "write"]},
                    "language": {"type": "string", "description": "The language it writes in, as `en`."},
                    "spec": {
                        "type": "object",
                        "description": "The version's other keys, as the REST API takes them: `limits`, "
                        "`budget`, `skills`, `mcp_servers`, `knowledge`, `network`.",
                    },
                },
                [*required, "slug"],
            ),
            True,
            _save_agent,
            needs=Permission.AGENT_PROJECT_MANAGE,
        ),
        Tool(
            REQUEST_MCP_SERVER,
            "Ask for an MCP server or a plugin",
            "Ask the organisation's administrators for an MCP server or a plugin it lacks: `entry_id` of the "
            "catalogue or `plugin` by its name (both from browse_library), or the `url` of a server the "
            "catalogue does not list, with a `reason`. They approve or refuse "
            "it in their inbox; nothing is installed before. An administrator installs it instead.",
            schema(
                {
                    **organisation,
                    "entry_id": {"type": "string", "maxLength": 64},
                    "url": {"type": "string", "maxLength": 500},
                    "plugin": {"type": "string", "maxLength": 63},
                    "reason": {"type": "string", "maxLength": 500},
                },
                [],
            ),
            True,
            _request_mcp_server,
        ),
        Tool(
            UPDATE_PROJECT,
            "Rename a project",
            "Change a project's `name`, or the notes its assistant reads (`assistant_notes`). The slug never "
            "changes. Its other settings stay in the console. Needs to own the project.",
            schema(
                {
                    **project,
                    "name": {"type": "string", "minLength": 1, "maxLength": 200},
                    "assistant_notes": {"type": "string"},
                },
                required,
            ),
            True,
            _update_project,
            needs=Permission.PROJECT_WRITE,
        ),
        Tool(
            DEACTIVATE_WORKFLOW,
            "Retire a workflow",
            "Stop a workflow of a project from receiving new work items. Those already in it finish on their "
            "version. Refused for the default workflow and for the target of a routing rule: change the "
            "routing first (set_workflow_routing). Needs the right to write workflows.",
            schema(
                {**project, "name": {"type": "string", "minLength": 1, "maxLength": 64}}, [*required, "name"]
            ),
            True,
            _deactivate_workflow,
            needs=Permission.WORKFLOW_WRITE,
        ),
        Tool(
            ARCHIVE_PROJECT,
            "Archive a project",
            "Retire a project the person owns: it receives no more work items and leaves the lists, its "
            "history stays readable. Use it only when the person asked for it, and repeat the project's slug "
            "in `confirm`. Nothing is erased.",
            schema(
                {
                    **project,
                    "confirm": {"type": "string", "description": "The project's slug, repeated."},
                },
                [*required, "confirm"],
            ),
            True,
            _archive_project,
            needs=Permission.PROJECT_ARCHIVE,
        ),
    ]
