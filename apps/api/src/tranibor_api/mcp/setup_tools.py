# SPDX-License-Identifier: Apache-2.0
"""The tools that set up a project through the MCP door (ADR 0311).

`describe_project` reads what a project is set up with; `create_project` creates one. Each write calls the
very function the REST API serves (`services.project_creation.create_project_as` for `createProject`), as the
person, through `route_calls.call_route`: the rights, the validation and the audit rows are the route's, the
door adds the savepoint and the `canal: mcp` of the rows. A tool the person may not use is not announced
(`tools.announced_tools`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from tranibor_contracts import ProjectConfig

from ..db.models import Connector, Project, WorkflowDef
from ..rbac import Permission
from ..schemas import ProjectCreate
from ..services import default_workflow
from ..services.conversation_project_proposals import NAME_MAX, REPOSITORIES_MAX, URL_MAX, slug_of
from ..services.conversation_project_proposals import _config as project_config
from ..services.project_creation import create_project_as
from ..services.project_sources import sources_of
from .route_calls import body_of, call_route

if TYPE_CHECKING:
    from .tools import Context, Tool

CREATE_PROJECT = "create_project"
DESCRIBE_PROJECT = "describe_project"
#: What a person may do in a project, as `describe_project` says it, by the permission that allows it.
_MAY = {
    "open_and_control_work_items": Permission.ITEM_CONTROL,
    "draft_and_take_decisions": Permission.ITEM_DECIDE,
    "write_workflows_and_routing": Permission.WORKFLOW_WRITE,
    "change_settings": Permission.PROJECT_WRITE,
    "manage_members": Permission.MEMBER_MANAGE,
}


def _refused(message: str) -> Exception:
    from .tools import ToolRefused

    return ToolRefused(message)


def _url(ctx: Context, slug: str, suffix: str = "") -> str:
    return f"{ctx.console}/p/{slug}{suffix}"


async def _tracker(ctx: Context, project: Project) -> str:
    """`internal` when the platform keeps the work items, else the tracker connector's type."""
    kind = (
        await ctx.session.execute(
            select(Connector.type).where(Connector.project_id == project.id, Connector.kind == "tracker")
        )
    ).scalar_one_or_none()
    return "internal" if kind is None or kind in {"internal", "fake"} else str(kind)


async def _describe_project(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    from .tools import project_of

    project, org = await project_of(ctx, arguments)
    principal = ctx.caller.principal
    rows = (
        await ctx.session.execute(
            select(WorkflowDef.name, WorkflowDef.version)
            .where(WorkflowDef.project_id == project.id, WorkflowDef.is_active.is_(True))
            .order_by(WorkflowDef.name)
        )
    ).all()
    default = project.default_workflow
    if not default:
        row = await default_workflow(ctx.session, project.id)
        default = row.name if row is not None else None
    held = principal.permissions(org, project.slug)
    role = principal.role_for(org, project.slug)
    structured: dict[str, Any] = {
        "project": f"{org}:{project.slug}",
        "name": project.name,
        "status": project.status,
        "template": project.template_ref,
        "repositories": sources_of(project),
        "tracker": await _tracker(ctx, project),
        "default_workflow": default,
        "workflows": [
            {
                "name": name,
                "version": version,
                "default": name == default,
                "console_url": _url(ctx, project.slug, f"/workflows/{name}"),
            }
            for name, version in rows
        ],
        "routing": {
            "default": default,
            "rules": list(project.workflow_routing or []),
            "strategy": project.routing_strategy or "labels",
            "hints": dict(project.routing_hints or {}),
        },
        "your_role": str(role) if role is not None else None,
        "you_may": {what: permission in held for what, permission in _MAY.items()},
        "console_url": _url(ctx, project.slug),
        "settings_url": _url(ctx, project.slug, "/settings"),
    }
    repositories = ", ".join(r["url"] for r in structured["repositories"]) or "none declared"
    rules = structured["routing"]["rules"]
    may = [what.replace("_", " ") for what, allowed in structured["you_may"].items() if allowed]
    versions = ", ".join(f"{n} v{v}" for n, v in rows) or "none active"
    text = (
        f"{structured['project']} — {project.name} ({project.status}).\n"
        f"- repositories: {repositories}\n"
        f"- tracker: {structured['tracker']}\n"
        f"- workflows: {versions}; default: {default or 'none'}\n"
        f"- routing: {len(rules)} rule(s), strategy {structured['routing']['strategy']}\n"
        f"- your role: {structured['your_role'] or 'none'}; you may: {', '.join(may) or 'read only'}\n"
        f"Settings: {structured['settings_url']}"
    )
    return text, structured


def _organisation(ctx: Context, arguments: dict[str, Any]) -> str:
    """The organisation the project goes to: the one named, else the only one the person may create in."""
    from .tools import _organisations_holding

    allowed = _organisations_holding(ctx, Permission.PROJECT_CREATE)
    requested = arguments.get("organisation")
    if isinstance(requested, str) and requested:
        if requested not in allowed:
            # The same words for an organisation that does not exist and one the person may not create in.
            raise _refused(f"organisation `{requested}` not found, or you may not create projects in it")
        return requested
    if len(allowed) == 1:
        return allowed[0]
    raise _refused(f"argument `organisation` missing: one of {', '.join(allowed)}")


def _repositories(arguments: dict[str, Any]) -> tuple[list[str], str | None]:
    urls = arguments.get("repositories") or []
    if not isinstance(urls, list) or not all(isinstance(u, str) and u.strip() for u in urls):
        raise _refused("`repositories` is a list of repository URLs, as https://github.com/acme/app")
    urls = [u.strip() for u in urls]
    primary = arguments.get("primary")
    if primary is None:
        return urls, urls[0] if urls else None
    if not isinstance(primary, str) or primary.strip() not in urls:
        raise _refused("`primary` must be one of `repositories`")
    return urls, primary.strip()


async def _create_project(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    from ..services.organisations import organisation_by_slug

    org = _organisation(ctx, arguments)
    name = arguments.get("name")
    if not isinstance(name, str) or not name.strip():
        raise _refused("argument `name` missing: the project's name, as people read it")
    slug = arguments.get("slug") or slug_of(name)
    urls, primary = _repositories(arguments)
    config = body_of(ProjectConfig, project_config(str(slug), org, urls, primary))
    fields: dict[str, Any] = {"slug": slug, "name": name.strip(), "config": config}
    if arguments.get("template"):
        fields["template_ref"] = arguments["template"]
    if arguments.get("default_workflow"):
        fields["default_workflow"] = arguments["default_workflow"]
    body = body_of(ProjectCreate, fields)
    ctx.target_org_id = (await organisation_by_slug(ctx.session, org)).id
    principal = ctx.caller.principal
    dto = await call_route(ctx, lambda: create_project_as(ctx.session, principal, org, body))
    project = await ctx.session.get(Project, dto.id)
    assert project is not None  # just created, in this session
    default = project.default_workflow or dto.workflow_name
    link = _url(ctx, dto.slug)
    text = (
        f"Project {org}:{dto.slug} ({dto.name}) created as a draft; you own it. Tracker: internal (the "
        f"platform keeps its work items; an external tracker is chosen in its settings). Default workflow: "
        f"{default or 'none'}. Next: describe_workflow and list_workflows read what it has; create_work_item "
        f"opens work in it. Console: {link}"
    )
    return text, {
        "project": f"{org}:{dto.slug}",
        "project_id": dto.id,
        "name": dto.name,
        "status": dto.status,
        "repositories": sources_of(project),
        "tracker": "internal",
        "default_workflow": default,
        "console_url": link,
        "settings_url": _url(ctx, dto.slug, "/settings"),
    }


def setup_tools(ctx: Context) -> list[Tool]:
    """The door's project setup tools, as announced for THIS context. `create_project` targets an
    organisation: it is not offered on a project's door or to a project-bound token."""
    from .tools import Tool, project_schema

    project = project_schema(ctx)
    required_project = ["project"] if project else []
    tools = [
        Tool(
            DESCRIBE_PROJECT,
            "Describe a project's setup",
            "How a project is set up: its repositories, its tracker (internal or external), its active "
            "workflows and their versions, the default one, the routing rules that choose a work item's "
            "workflow, your role and what it lets you do, with the console links. project_overview says how "
            "its work stands; this says how it is configured.",
            {
                "type": "object",
                "properties": project,
                "required": required_project,
                "additionalProperties": False,
            },
            False,
            _describe_project,
        ),
    ]
    if ctx.project is None:
        tools.append(
            Tool(
                CREATE_PROJECT,
                "Create a project",
                "Create a project in an organisation where you may (an organisation administrator): a "
                "draft you own, with its repositories and the internal tracker (the platform keeps its work "
                "items). "
                "Without `template` it gets the default workflow; `default_workflow` names one the template "
                "brings. Refused, in the API's words, for a slug that exists or is reserved. An external "
                "tracker, connectors and secrets are set in the console, never here.",
                {
                    "type": "object",
                    "properties": {
                        "organisation": {
                            "type": "string",
                            "description": "The organisation's slug; left out, the only one you may use.",
                        },
                        "name": {"type": "string", "minLength": 1, "maxLength": NAME_MAX},
                        "slug": {
                            "type": "string",
                            "pattern": "^[a-z0-9][a-z0-9-]{0,62}$",
                            "description": "Left out, made from the name.",
                        },
                        "repositories": {
                            "type": "array",
                            "items": {"type": "string", "maxLength": URL_MAX},
                            "maxItems": REPOSITORIES_MAX,
                            "description": "Repository URLs, as https://github.com/acme/app.",
                        },
                        "primary": {
                            "type": "string",
                            "description": "The main repository, one of `repositories`; left out, the first.",
                        },
                        "template": {"type": "string", "description": "A project template's name."},
                        "default_workflow": {
                            "type": "string",
                            "description": "The default workflow, one the template brings.",
                        },
                    },
                    "required": ["name"],
                    "additionalProperties": False,
                },
                True,
                _create_project,
                needs=Permission.PROJECT_CREATE,
                named_only=True,
                org_level=True,
            )
        )
    return tools
