# SPDX-License-Identifier: Apache-2.0
"""The administration tools of the MCP door (ADR 0271): an organisation's administrator, with a token of the
`mcp:admin` scope, reads and runs the plugin, connector, policy-ceiling and member operations of the console.

The door's two rules hold (ADR 0030):
- a tool the person may not use is NOT announced, and calling it answers -32602 like an unknown tool: these
  tools exist only on the root door, for a person (not an agent, a machine account, an outpost or a project's
  token) whose token carries `mcp:admin` and who is `org_admin` of at least one organisation;
- NO tool decides. A second administrator's approval, a secret's value, the removal of the policy ceiling and
  the grant or the change of an `org_admin` role are a person's gestures in the console: the tool returns the
  console link.

Every write calls the SAME route function the REST API serves (`routers/plugins.py`,
`routers/org_connectors.py`,
`routers/workflows.py`, `routers/admin.py`): the rights check, the validation, the second-administrator gate
and the audit rows are theirs, not copied here. The door adds one `mcp.admin.write` audit row naming the
channel, like a draft's (ADR 0163), and the usual `mcp.call` row counts the write against the day's budget.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError
from pydantic_core import to_jsonable_python
from sqlalchemy import select
from tranibor_contracts import Role

from ..audit import record
from ..config import Settings, get_settings
from ..db.models import AuditLog, Membership, User
from ..errors import ApiError
from ..rbac import Permission
from ..schemas.plugins import PLUGIN_NAME, PluginInstall, PluginServerInstanceCreate, PluginUpgrade
from ..services.organisations import organisation_by_slug

if TYPE_CHECKING:
    from .tools import Context, Executor, Tool

ADMIN_SCOPE = "mcp:admin"

_ORG = {
    "type": "string",
    "description": "The organisation's slug (an organisation you administer).",
}
_PLUGIN = {"type": "string", "pattern": PLUGIN_NAME, "description": "An installed plugin's name."}
_NAME = r"^[a-z][a-z0-9-]{1,62}$"
_INSTANCE = r"^[a-z][a-z0-9-]{1,47}$"
#: What the tools refuse to carry, and where the person does it instead.
_SECRET_WORDS = ("secret", "password", "token", "api_key", "apikey")
#: The roles the door sets. `org_admin` is the console's: it widens who administers. `space_owner` is no
#: membership's: a member's space gives it (ADR 0348 §4).
SETTABLE_ROLES = tuple(role.value for role in Role if role not in (Role.ORG_ADMIN, Role.SPACE_OWNER))


def administered(ctx: Context) -> list[str]:
    """The organisations this client administers THROUGH THE DOOR: none unless it is a person's own token
    of the `mcp:admin` scope on the root door. An agent, a machine account, a project-bound token and an
    assistant's connector never administer (ADR 0271 point 1)."""
    caller, principal = ctx.caller, ctx.caller.principal
    if (
        ADMIN_SCOPE not in caller.scopes
        or ctx.project is not None
        or ctx.assistant is not None
        or caller.agent is not None
        or caller.bound_project is not None
        or principal.kind != "user"
    ):
        return []
    return sorted(org for org, role in principal.org_roles.items() if role == Role.ORG_ADMIN)


def _settings() -> Settings:
    """The deployment's settings with the legacy token routes closed: the ADR 0231 waiver is a person's
    gesture, and the door is not a person's session even where the deployment still lets tokens install."""
    return get_settings().model_copy(update={"legacy_decision_routes": ""})


#: The REST route functions the writes call, handed over by `routers/mcp_admin_routes.py` at start-up: nothing
#: outside `routers/` imports a router (ADR 0099), so the routers register themselves with the door.
_ROUTES: dict[str, Any] = {}


def register_routes(modules: dict[str, Any]) -> None:
    _ROUTES.update(modules)


def _routes(name: str) -> Any:
    if name not in _ROUTES:  # a start-up defect, not a refusal: the routers register in `main.py`
        raise RuntimeError(f"the administration tools were not given the `{name}` routes")
    return _ROUTES[name]


async def _org(ctx: Context, arguments: dict[str, Any]) -> Any:
    slug = arguments.get("org")
    if not isinstance(slug, str) or slug not in administered(ctx):
        from .tools import ToolRefused

        # The same words for an organisation that does not exist and one the person does not administer.
        raise ToolRefused(f"organisation `{slug}` not found, or you do not administer it")
    organisation = await organisation_by_slug(ctx.session, slug)
    ctx.target_org_id = organisation.id
    return organisation


def _json(value: Any) -> Any:
    """Plain JSON of a route's answer, models nested in lists and dicts included."""
    return to_jsonable_python(value)


def _refuse_unknown(arguments: dict[str, Any], allowed: set[str]) -> None:
    from .tools import ToolRefused

    for key in arguments:
        if key not in allowed:
            if any(word in key.lower() for word in _SECRET_WORDS):
                raise ToolRefused(
                    f"`{key}` is refused: a secret is typed by a person in the console, "
                    "never through a model. "
                    "Give the person the console link of the connector."
                )
            raise ToolRefused(f"unknown argument `{key}`")


def _validated[M: BaseModel](model: type[M], data: dict[str, Any]) -> M:
    from .tools import ToolRefused

    try:
        return model.model_validate(data)
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
        raise ToolRefused(f"422: {problems}") from error


def _name(arguments: dict[str, Any], key: str, pattern: str) -> str:
    import re

    from .tools import ToolRefused

    value = arguments.get(key)
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ToolRefused(f"422: `{key}` must match {pattern}")
    return value


async def _run(ctx: Context, tool: str, organisation: Any, call: Callable[[], Any], **shown: Any) -> Any:
    """One REST route function, called as the person, in a savepoint (a refusal leaves nothing half
    done), then
    the door's own audit row. The route's refusals reach the model as the API words them."""
    from .tools import ToolRefused, _via

    try:
        async with ctx.session.begin_nested():
            result = await call()
            await record(
                ctx.session,
                ctx.caller.principal,
                "mcp.admin.write",
                org_id=organisation.id,
                target_type="organization",
                target_id=organisation.id,
                tool=tool,
                via=_via(ctx),
                **shown,
            )
    except ApiError as error:
        detail = error.detail or error.title
        raise ToolRefused(f"{error.status_code} {error.title}: {detail}") from error
    return result


async def _read(call: Callable[[], Any]) -> Any:
    from .tools import ToolRefused

    try:
        return await call()
    except ApiError as error:
        raise ToolRefused(f"{error.status_code} {error.title}: {error.detail or error.title}") from error


def _link(ctx: Context, path: str) -> str:
    return f"{ctx.console}{path}"


def _result(text: str, **structure: Any) -> tuple[str, Any]:
    return text, _json(structure)


# ───────────────────────────── reads ─────────────────────────────


async def _list_plugins(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("plugins")

    _refuse_unknown(arguments, {"org", "check_updates"})
    organisation = await _org(ctx, arguments)
    call = router.check_plugin_updates if arguments.get("check_updates") else router.list_plugins
    listed = await _read(lambda: call(organisation.slug, ctx.session, ctx.caller.principal, _settings()))
    updates = [p.name for p in listed.items if p.latest and p.latest != p.version]
    return _result(
        f"{len(listed.items)} plugin(s) installed in {organisation.slug}; "
        f"{len(updates)} with a newer version: {', '.join(updates) or 'none'}.",
        plugins=listed,
        updates_available=updates,
    )


async def _list_profiles(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("plugins")

    _refuse_unknown(arguments, {"org"})
    organisation = await _org(ctx, arguments)
    listed = await _read(
        lambda: router.list_plugin_profiles(organisation.slug, ctx.session, ctx.caller.principal)
    )
    return _result(f"{len(listed.items)} plugin profile(s).", profiles=listed)


async def _list_instances(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("plugins")

    _refuse_unknown(arguments, {"org", "plugin", "server"})
    organisation = await _org(ctx, arguments)
    plugin, server = _name(arguments, "plugin", PLUGIN_NAME), _name(arguments, "server", PLUGIN_NAME)
    listed = await _read(
        lambda: router.list_server_instances(
            organisation.slug, plugin, server, ctx.session, ctx.caller.principal
        )
    )
    return _result(f"{len(listed.items)} instance(s) of {plugin}/{server}.", instances=listed)


async def _list_approvals(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("plugins")

    _refuse_unknown(arguments, {"org"})
    organisation = await _org(ctx, arguments)
    listed = await _read(
        lambda: router.list_plugin_approvals(
            organisation.slug, ctx.session, ctx.caller.principal, _settings()
        )
    )
    link = _link(ctx, "/library/plugins")
    return _result(
        f"{len(listed.items)} plugin request(s) wait for a second administrator, who decides in the console: "
        f"{link}",
        approvals=listed,
        confirm_url=link,
    )


async def _list_connectors(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    from ..deps import Page

    router = _routes("org_connectors")

    _refuse_unknown(arguments, {"org", "query", "kind", "limit"})
    organisation = await _org(ctx, arguments)
    limit = arguments.get("limit", 50)
    page = Page(limit=limit if isinstance(limit, int) and 1 <= limit <= 200 else 50)
    listed = await _read(
        lambda: router.list_org_connectors(
            organisation.slug,
            ctx.session,
            ctx.caller.principal,
            page,
            q=arguments.get("query"),
            kind=arguments.get("kind"),
            type_=None,
            summary=True,
        )
    )
    items = []
    for item in listed.items:
        row = _json(item)
        # The configuration is not secret; the references of the secrets are not for a model either.
        row.pop("secret_refs", None)
        row["console_url"] = _link(ctx, f"/connectors/installed/{item.name}")
        items.append(row)
    return _result(f"{len(items)} connector(s) in {organisation.slug}.", connectors=items)


async def _list_members(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    from ..deps import Page

    router = _routes("admin")

    _refuse_unknown(arguments, {"org", "query", "limit"})
    organisation = await _org(ctx, arguments)
    limit = arguments.get("limit", 50)
    page = Page(limit=limit if isinstance(limit, int) and 1 <= limit <= 200 else 50)
    listed = await _read(
        lambda: router.list_members(
            organisation.slug, ctx.session, ctx.caller.principal, page, project=None, q=arguments.get("query")
        )
    )
    return _result(f"{len(listed.items)} member row(s) in {organisation.slug}.", members=listed.items)


async def _get_ceiling(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("workflows")

    _refuse_unknown(arguments, {"org"})
    organisation = await _org(ctx, arguments)
    dto = await _read(lambda: router.get_policy_ceiling(organisation.slug, ctx.session, ctx.caller.principal))
    return _result(f"Policy ceiling of {organisation.slug}: {'set' if dto.ceiling else 'none'}.", ceiling=dto)


async def _list_audit(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    from ..schemas import AuditEntry
    from ..services.audit_personal import masked
    from .tools import ToolRefused

    _refuse_unknown(arguments, {"org", "limit", "action", "target_type"})
    organisation = await _org(ctx, arguments)
    if not ctx.caller.principal.can(Permission.AUDIT_READ, organisation.slug):
        raise ToolRefused("403 Forbidden: reading the audit log is reserved for owners and administrators")
    limit = arguments.get("limit", 20)
    limit = limit if isinstance(limit, int) and 1 <= limit <= 100 else 20
    query = select(AuditLog).where(AuditLog.org_id == organisation.id)
    if isinstance(arguments.get("action"), str):
        query = query.where(AuditLog.action == arguments["action"])
    if isinstance(arguments.get("target_type"), str):
        query = query.where(AuditLog.target_type == arguments["target_type"])
    rows = (await ctx.session.execute(query.order_by(AuditLog.ts.desc()).limit(limit))).scalars().all()
    reader = ctx.caller.principal.user_id
    entries = [masked(AuditEntry.model_validate(row), reader) for row in rows]
    link = _link(ctx, "/admin/audit")
    return _result(
        f"{len(entries)} most recent audit entr(ies) of {organisation.slug}, newest first; the whole "
        f"log: {link}",
        entries=entries,
    )


# ───────────────────────────── writes ─────────────────────────────


def _pending(ctx: Context, organisation: Any, response: Any, what: str) -> tuple[str, Any]:
    body = json.loads(response.body)
    link = _link(ctx, "/library/plugins")
    text = (
        f"NOT {what} yet: this plugin brings a server, so ANOTHER administrator must approve it "
        f"(approval {body['approval_id']}: {body['reason']}). Nothing was installed. They decide in the "
        f"console, "
        f"under their own session: {link}. Tell the person so; never claim it is done."
    )
    return text, {
        "status": "pending_approval",
        "approval_id": body["approval_id"],
        "reason": body["reason"],
        "pending_actions": [
            {"id": body["approval_id"], "summary": text.split(":", maxsplit=1)[0], "confirm_url": link}
        ],
    }


async def _install(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    from fastapi.responses import JSONResponse

    router = _routes("plugins")

    _refuse_unknown(arguments, {"org", "source", "name", "version"})
    organisation = await _org(ctx, arguments)
    body = _validated(PluginInstall, {k: arguments.get(k) for k in ("source", "name", "version")})
    result = await _run(
        ctx,
        "admin_install_plugin",
        organisation,
        lambda: router.install_plugin(
            organisation.slug, body, ctx.session, ctx.caller.principal, _settings()
        ),
        plugin=body.name,
        version=body.version,
    )
    if isinstance(result, JSONResponse):
        return _pending(ctx, organisation, result, "installed")
    return _result(f"Installed `{result.name}` {result.version} in {organisation.slug}.", plugin=result)


async def _upgrade(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    from fastapi.responses import JSONResponse

    router = _routes("plugins")

    _refuse_unknown(arguments, {"org", "name", "version"})
    organisation = await _org(ctx, arguments)
    name = _name(arguments, "name", PLUGIN_NAME)
    body = _validated(PluginUpgrade, {"version": arguments.get("version")})
    result = await _run(
        ctx,
        "admin_upgrade_plugin",
        organisation,
        lambda: router.upgrade_plugin(
            organisation.slug, name, ctx.session, ctx.caller.principal, _settings(), body
        ),
        plugin=name,
        version=body.version,
    )
    if isinstance(result, JSONResponse):
        return _pending(ctx, organisation, result, "upgraded")
    return _result(
        f"Upgraded `{name}` from {result.previous_version} to {result.plugin.version}.", upgrade=result
    )


async def _uninstall(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("plugins")

    _refuse_unknown(arguments, {"org", "name"})
    organisation = await _org(ctx, arguments)
    name = _name(arguments, "name", PLUGIN_NAME)
    result = await _run(
        ctx,
        "admin_uninstall_plugin",
        organisation,
        lambda: router.uninstall_plugin(
            organisation.slug, name, ctx.session, ctx.caller.principal, _settings()
        ),
        plugin=name,
    )
    return _result(f"Uninstalled `{name}` {result.version} from {organisation.slug}.", uninstalled=result)


async def _create_instance(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("plugins")

    _refuse_unknown(arguments, {"org", "plugin", "server", "name"})
    organisation = await _org(ctx, arguments)
    plugin, server = _name(arguments, "plugin", PLUGIN_NAME), _name(arguments, "server", PLUGIN_NAME)
    body = _validated(PluginServerInstanceCreate, {"name": arguments.get("name")})
    created = await _run(
        ctx,
        "admin_create_server_instance",
        organisation,
        lambda: router.create_server_instance(
            organisation.slug, plugin, server, body, ctx.session, ctx.caller.principal, _settings()
        ),
        plugin=plugin,
        server=server,
        instance=body.name,
    )
    link = _link(ctx, f"/connectors/installed/{created.name}")
    return _result(
        f"Instance `{created.name}` of {plugin}/{server} created ({created.state}). Configure its non-secret "
        f"fields with admin_update_connector; its secrets are typed in the console: {link}",
        instance=created,
        console_url=link,
    )


async def _delete_instance(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("plugins")

    _refuse_unknown(arguments, {"org", "plugin", "server", "instance"})
    organisation = await _org(ctx, arguments)
    plugin, server = _name(arguments, "plugin", PLUGIN_NAME), _name(arguments, "server", PLUGIN_NAME)
    instance = _name(arguments, "instance", _INSTANCE)
    await _run(
        ctx,
        "admin_delete_server_instance",
        organisation,
        lambda: router.delete_server_instance(
            organisation.slug, plugin, server, instance, ctx.session, ctx.caller.principal, _settings()
        ),
        plugin=plugin,
        server=server,
        instance=instance,
    )
    return _result(f"Instance `{instance}` of {plugin}/{server} deleted.", deleted=instance)


async def _update_connector(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("org_connectors")
    from ..schemas import OrgConnectorUpdate

    _refuse_unknown(
        arguments, {"org", "name", "config", "allow_egress", "description", "title", "website_url"}
    )
    organisation = await _org(ctx, arguments)
    name = _name(arguments, "name", _NAME)
    fields: dict[str, Any] = {
        k: arguments[k]
        for k in ("config", "allow_egress", "description", "title", "website_url")
        if k in arguments
    }
    body = _validated(OrgConnectorUpdate, fields)
    dto = await _run(
        ctx,
        "admin_update_connector",
        organisation,
        lambda: router.update_org_connector(organisation.slug, name, body, ctx.session, ctx.caller.principal),
        connector=name,
        fields=sorted(fields),
    )
    row = _json(dto)
    row.pop("secret_refs", None)
    link = _link(ctx, f"/connectors/installed/{name}")
    return _result(
        f"Connector `{name}` updated ({', '.join(sorted(fields)) or 'nothing'}). Its secrets are typed by a "
        f"person in the console: {link}",
        connector=row,
        console_url=link,
    )


async def _set_ceiling(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("workflows")
    from ..schemas.definitions import PolicyCeilingPut
    from .tools import ToolRefused

    _refuse_unknown(arguments, {"org", "ceiling"})
    organisation = await _org(ctx, arguments)
    ceiling = arguments.get("ceiling")
    if not isinstance(ceiling, dict) or not ceiling:
        raise ToolRefused(
            "removing the policy ceiling lifts every cap at once: a person does it in the console "
            f"({_link(ctx, '/admin/policy-ceiling')}). Give `ceiling` a non-empty object to set it."
        )
    body = _validated(PolicyCeilingPut, {"ceiling": ceiling})
    dto = await _run(
        ctx,
        "admin_set_policy_ceiling",
        organisation,
        lambda: router.put_policy_ceiling(organisation.slug, body, ctx.session, ctx.caller.principal),
        sections=sorted(ceiling),
    )
    return _result(f"Policy ceiling of {organisation.slug} set.", ceiling=dto)


async def _set_member_role(ctx: Context, arguments: dict[str, Any]) -> tuple[str, Any]:
    router = _routes("admin")
    from ..schemas import MembershipUpsert
    from .tools import ToolRefused

    _refuse_unknown(arguments, {"org", "email", "role"})
    organisation = await _org(ctx, arguments)
    link = _link(ctx, "/admin/members")
    email, role = arguments.get("email"), arguments.get("role")
    if role == Role.ORG_ADMIN.value:
        raise ToolRefused(
            f"granting `org_admin` widens who administers: a person does it in the console ({link})."
        )
    if not isinstance(email, str) or role not in SETTABLE_ROLES:
        raise ToolRefused(f"422: give an `email` and a `role` among {', '.join(SETTABLE_ROLES)}")
    held = (
        await ctx.session.execute(
            select(Membership.role)
            .join(User, Membership.user_id == User.id)
            .where(
                Membership.org_id == organisation.id,
                Membership.project_id.is_(None),
                User.email == email,
            )
        )
    ).scalar_one_or_none()
    if held is None:
        raise ToolRefused(
            f"`{email}` is not a member of {organisation.slug}: inviting someone is a person's gesture in "
            f"the "
            f"console ({link}); this tool changes the role of an existing member."
        )
    if held == Role.ORG_ADMIN.value:
        raise ToolRefused(f"changing an administrator's role is a person's gesture in the console ({link}).")
    body = _validated(MembershipUpsert, {"email": email, "role": role})
    dto = await _run(
        ctx,
        "admin_set_member_role",
        organisation,
        lambda: router.add_member(organisation.slug, body, ctx.session, ctx.caller.principal),
        member=email,
        previous=held,
        role=role,
    )
    return _result(f"`{email}` is now `{dto.role}` in {organisation.slug} (was `{held}`).", member=dto)


# ───────────────────────────── the catalogue ─────────────────────────────


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {"org": _ORG, **properties},
        "required": ["org", *required],
        "additionalProperties": False,
    }


def admin_tools() -> list[Tool]:
    """The administration catalogue; `announced_tools` offers it to `administered` clients only."""
    from .tools import Tool

    def read(name: str, title: str, description: str, schema: dict[str, Any], run: Executor) -> Tool:
        return Tool(name, title, description, schema, False, run)

    def write(name: str, title: str, description: str, schema: dict[str, Any], run: Executor) -> Tool:
        return Tool(name, title, description, schema, True, run, needs=Permission.TOOLS_GRANT)

    server = {
        "plugin": _PLUGIN,
        "server": {"type": "string", "pattern": PLUGIN_NAME, "description": "The server's name."},
    }
    return [
        read(
            "admin_list_plugins",
            "List installed plugins",
            "List the plugins installed in an organisation you administer, with their version, source and "
            "the "
            "latest version offered. `check_updates` reads the sources again first, so a version published a "
            "minute ago shows.",
            _schema({"check_updates": {"type": "boolean", "default": False}}, []),
            _list_plugins,
        ),
        read(
            "admin_list_plugin_profiles",
            "List plugin profiles",
            "List the profiles the installed plugins declare, with their implementations and server "
            "instances.",
            _schema({}, []),
            _list_profiles,
        ),
        read(
            "admin_list_server_instances",
            "List a plugin server's instances",
            "List the named instances of one plugin's server and their state (unconfigured, ready, "
            "failing...).",
            _schema(server, ["plugin", "server"]),
            _list_instances,
        ),
        read(
            "admin_list_plugin_approvals",
            "List plugin requests waiting for a second administrator",
            "List the plugin installs and upgrades that wait for ANOTHER administrator, with the console "
            "link "
            "where they decide. You cannot approve one.",
            _schema({}, []),
            _list_approvals,
        ),
        read(
            "admin_list_connectors",
            "List the organisation's connectors",
            "List the organisation's connectors (MCP servers, directories, gateways...) with their "
            "non-secret configuration, status and console link. Secret values are never returned.",
            _schema(
                {
                    "query": {"type": "string", "maxLength": 200, "description": "Part of a name."},
                    "kind": {"type": "string", "maxLength": 32},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
                },
                [],
            ),
            _list_connectors,
        ),
        read(
            "admin_list_members",
            "List the organisation's members",
            "List who belongs to the organisation and their role; `query` matches part of an e-mail.",
            _schema(
                {
                    "query": {"type": "string", "maxLength": 200},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
                },
                [],
            ),
            _list_members,
        ),
        read(
            "admin_get_policy_ceiling",
            "Read the policy ceiling",
            "Read the caps every project policy of the organisation stays under.",
            _schema({}, []),
            _get_ceiling,
        ),
        read(
            "admin_list_audit",
            "Read the organisation's audit log",
            "Read the most recent audit entries of the organisation, newest first; optionally one `action` "
            "(such as `plugin.install`) or one `target_type`.",
            _schema(
                {
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                    "action": {"type": "string", "maxLength": 100},
                    "target_type": {"type": "string", "maxLength": 100},
                },
                [],
            ),
            _list_audit,
        ),
        write(
            "admin_install_plugin",
            "Install a plugin",
            "Install a plugin from a source in an organisation you administer. A plugin that brings a server "
            "needs a SECOND administrator: the call then answers `pending_approval` with the console link, "
            "and "
            "nothing is installed until they approve it there. Never claim it is installed in that case.",
            _schema(
                {
                    "source": {"type": "string", "pattern": PLUGIN_NAME},
                    "name": {"type": "string", "pattern": PLUGIN_NAME},
                    "version": {"type": "string", "minLength": 1, "maxLength": 128},
                },
                ["source", "name", "version"],
            ),
            _install,
        ),
        write(
            "admin_upgrade_plugin",
            "Upgrade a plugin",
            "Upgrade an installed plugin to a version (the latest by default). The same second-administrator "
            "gate as an install: a `pending_approval` answer means nothing changed yet.",
            _schema(
                {"name": _PLUGIN, "version": {"type": "string", "minLength": 1, "maxLength": 128}}, ["name"]
            ),
            _upgrade,
        ),
        write(
            "admin_uninstall_plugin",
            "Uninstall a plugin",
            "Uninstall a plugin and what it brought; says what was removed and what is kept.",
            _schema({"name": _PLUGIN}, ["name"]),
            _uninstall,
        ),
        write(
            "admin_create_server_instance",
            "Create a plugin server instance",
            "Create a named instance of an installed plugin's server. It starts unconfigured: set its "
            "non-secret fields with admin_update_connector; its secrets are typed in the console.",
            _schema(
                {
                    **server,
                    "name": {"type": "string", "pattern": _INSTANCE, "description": "The instance's name."},
                },
                ["plugin", "server", "name"],
            ),
            _create_instance,
        ),
        write(
            "admin_delete_server_instance",
            "Delete a plugin server instance",
            "Delete a named, non-default instance of a plugin's server.",
            _schema(
                {**server, "instance": {"type": "string", "pattern": _INSTANCE}},
                ["plugin", "server", "instance"],
            ),
            _delete_instance,
        ),
        write(
            "admin_update_connector",
            "Configure a connector",
            "Change a connector's NON-secret configuration (`config`), its description, the name people read "
            "(`title`), the link to its application (`website_url`) or whether it may "
            "reach hosts outside the allowlist (`allow_egress`); this also configures a plugin server's "
            "instance. A secret value is refused: a person types it in the console, and the answer gives "
            "the link.",
            _schema(
                {
                    "name": {"type": "string", "pattern": _NAME},
                    "config": {
                        "type": "object",
                        "description": "The connector's configuration, as its type declares.",
                    },
                    "allow_egress": {"type": "boolean"},
                    "description": {"type": "string", "maxLength": 500},
                    "title": {
                        "type": "string",
                        "maxLength": 80,
                        "description": "The name people read; empty: its server's own, else `name`.",
                    },
                    "website_url": {
                        "type": "string",
                        "maxLength": 500,
                        "description": "Where people open the application; empty: its server's own.",
                    },
                },
                ["name"],
            ),
            _update_connector,
        ),
        write(
            "admin_set_policy_ceiling",
            "Set the policy ceiling",
            "Set the caps every project policy of the organisation stays under (the whole ceiling, as "
            "`admin_get_policy_ceiling` returns it). Removing the ceiling is refused: a person does it in "
            "the "
            "console.",
            _schema({"ceiling": {"type": "object"}}, ["ceiling"]),
            _set_ceiling,
        ),
        write(
            "admin_set_member_role",
            "Change a member's role",
            "Change the organisation-wide role of an EXISTING member to a role other than `org_admin`. "
            "Inviting someone, granting or changing an administrator's role is a person's gesture in the "
            "console; the refusal gives the link.",
            _schema(
                {
                    "email": {"type": "string", "maxLength": 320},
                    "role": {"type": "string", "enum": list(SETTABLE_ROLES)},
                },
                ["email", "role"],
            ),
            _set_member_role,
        ),
    ]
