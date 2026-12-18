# SPDX-License-Identifier: Apache-2.0
"""A plugin's server as a project's tracker (plan S43 Decision 3, S43-07).

A project connector `tracker` of type `plugin` holds `{plugin, server}` and nothing else. Whenever the
platform builds that adapter (the API, the orchestrator, the connector test, the webhook), it reads the
organisation's connector of the server (S43-06) and injects what the adapter calls it with: the Service
URL the platform wrote, the server's bearer token, the transport (fakes and tests) and an audit hook.
Those values are never typed and never stored on the project connector.

A template whose `requires.connectors.tracker` is `plugin:<plugin>/<server>` wires that connector when a
project is created from it, and refuses when the plugin is not installed in the organisation, the server
is not its tracker, or the server is not running (`deployed`, or `ok` once a check reached it: #2193).

A template may name several trackers, in order of preference (ADR 0233): the project gets the first one
the organisation can use. A plugin's server is wired when it can be; a tracker type of the core (say
`servicenow`, ADR 0228) is always usable and wires nothing: the project's tracker is then set like any
other, with its settings and secrets (the new-project page's connector form). The creation is refused only
when no choice can be used, with the reason of each.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.plugin_servers import operation_timeouts
from tranibor_core.plugins import PLUGIN_TRACKER, template_trackers

from ..audit import record
from ..db.models import Connector, OrgConnector, OrgPlugin, Project
from ..errors import unprocessable
from ..logging import get_logger
from . import plugin_servers

log = get_logger(__name__)

KIND, TYPE = "tracker", "plugin"


async def server_connector(
    session: AsyncSession, org_id: str, plugin: str, server: str
) -> OrgConnector | None:
    """The organisation's connector of `plugin`'s server `server`, if the plugin brought it."""
    found = (
        await session.execute(
            select(OrgConnector).where(OrgConnector.org_id == org_id, OrgConnector.name == server)
        )
    ).scalar_one_or_none()
    declared = (found.plugin_server or {}) if found is not None else {}
    if declared.get("plugin") != plugin or declared.get("server") != server:
        return None
    return found


async def tracker_problem(session: AsyncSession, org_id: str, plugin: str, server: str) -> str | None:
    """Why `plugin:<plugin>/<server>` cannot be this organisation's tracker now, or `None`."""
    installed = (
        await session.execute(select(OrgPlugin).where(OrgPlugin.org_id == org_id, OrgPlugin.name == plugin))
    ).scalar_one_or_none()
    if installed is None:
        return f"the plugin `{plugin}` is not installed in this organisation"
    found = await server_connector(session, org_id, plugin, server)
    if found is None:
        return f"the plugin `{plugin}` runs no server `{server}` in this organisation"
    if "tracker" not in ((found.plugin_server or {}).get("implements") or []):
        return f"the server `{server}` of `{plugin}` does not implement the tracker profile"
    if found.status not in plugin_servers.RUNNING:
        detail = f": {found.last_error}" if found.last_error else ""
        state = f"`{found.status}`{detail}"
        return f"the server `{server}` of `{plugin}` is not running ({state}); configure it first"
    return None


def _auditor(caller: AsyncSession, org_id: str, connector_id: str) -> Any:
    async def write(tool: str, details: dict[str, Any]) -> None:
        from ..db.session import session_scope

        async with session_scope(orgs="*") as session:
            await record(
                session,
                None,
                f"tracker.plugin.{tool}",
                org_id=org_id,
                target_type="org_connector",
                target_id=connector_id,
                **details,
            )

    async def audit(tool: str, details: dict[str, Any]) -> None:
        # Its own transaction: the write happened in the server's system whatever the caller's
        # transaction does next, so its trace must not roll back with it. When the caller's
        # transaction has already written, the trace waits for that transaction's end, commit or
        # rollback: a second writer would wait for the lock its own caller holds (SQLite: 5 s, then
        # `database is locked` and no trace), and holds a second connection meanwhile (#2031).
        from ..db.session import after_end, wrote_in_transaction

        if wrote_in_transaction(caller):
            after_end(caller, lambda: write(tool, details))
        else:
            await write(tool, details)

    return audit


async def pin_plugin_tracker(
    session: AsyncSession, org_id: str, kind: str, type_: str, config: dict[str, Any]
) -> dict[str, Any]:
    """The configuration a `tracker/plugin` adapter is built with: `{plugin, server}` plus the URL, the
    token, the transport and the audit hook read from the organisation's connector of the server. Any
    other connector's configuration is returned as is. Without a usable server connector the URL and
    token are absent and the adapter's build fails, naming the plugin and the server."""
    if (kind, type_) != (KIND, TYPE):
        return config
    clean: dict[str, Any] = {k: config[k] for k in ("plugin", "server") if k in config}
    found = await server_connector(session, org_id, str(clean.get("plugin")), str(clean.get("server")))
    if found is None:
        return clean
    endpoint = await plugin_servers.server_endpoint(session, found)
    if endpoint is None:
        return clean
    return {
        **clean,
        "url": endpoint[0],
        "token": endpoint[1],
        "transport": plugin_servers.transport(),
        "audit": _auditor(session, org_id, found.id),
        # What each operation declares it may take (#2501).
        "operation_timeouts": operation_timeouts((found.plugin_server or {}).get("operations") or {}),
    }


async def wire_template_tracker(session: AsyncSession, project: Project) -> None:
    """A project born from a template that takes its tracker from `plugin:<plugin>/<server>` gets its
    tracker connector `{type: plugin, config: {plugin, server}}`, unless an earlier choice of the
    template's list was usable; when no choice is, the creation is refused (422)."""
    from .templates import template_manifest

    if not project.template_ref:
        return
    manifest, _ = await template_manifest(session, project.template_ref, project.org_id)
    choices = template_trackers(manifest)
    if not any(choice.startswith(PLUGIN_TRACKER) for choice in choices):
        return
    problems: list[str] = []
    for choice in choices:
        if not choice.startswith(PLUGIN_TRACKER):
            # A tracker of the core: usable everywhere, set by the caller with its own settings.
            if problems:
                log.info(
                    "template_tracker_fallback",
                    project=project.slug,
                    template=project.template_ref,
                    tracker=choice,
                    passed_over=problems,
                )
            return
        plugin, _, server = choice.removeprefix(PLUGIN_TRACKER).partition("/")
        problem = await tracker_problem(session, project.org_id, plugin, server)
        if problem is None:
            session.add(
                Connector(
                    project_id=project.id,
                    kind=KIND,
                    type=TYPE,
                    config={"plugin": plugin, "server": server},
                    status="unknown",
                )
            )
            await session.flush()
            return
        problems.append(f"`{choice}`: {problem}" if len(choices) > 1 else problem)
    wanted = choices[0] if len(choices) == 1 else " or ".join(f"`{c}`" for c in choices)
    raise unprocessable(
        f"the template `{project.template_ref}` takes its tracker from "
        + (f"`{wanted}`: {problems[0]}" if len(choices) == 1 else f"{wanted}: " + "; ".join(problems)),
        [{"loc": ["template_ref"], "msg": ", ".join(choices)}],
    )


__all__ = ["pin_plugin_tracker", "server_connector", "tracker_problem", "wire_template_tracker"]
