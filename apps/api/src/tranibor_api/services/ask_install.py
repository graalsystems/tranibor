# SPDX-License-Identifier: Apache-2.0
"""The house assistant: `ask`, installed and started in every organisation (ADR 0236 points 1 and 3, S63-51).

The bundled plugin `ask` (plugins/ask) ships the assistant every person of an organisation can talk to. This
reconcile installs it, the way the deployment's default plugins are (`plugin_defaults`): at start-up for every
organisation that exists, and when an organisation is created. It is idempotent and safe on every replica
(one PostgreSQL advisory lock per organisation):

- the plugin comes from the operator's offline directory (`TRANIBOR_PLUGINS_OFFLINE`) when it carries `ask`,
  else from the plugin directory baked in the image (`bundled_config`: `IMAGE_OFFLINE`,
  `Settings.plugins_bundled`), where
  the core ships it (S63-86: a deployment whose offline directory is its own, built from its own plugin list,
  still gets the house assistant). Either way under the same gate as any install, `plugins.lock` included;
  no other bundled plugin is reachable through this path. The same fallback serves the supply's `latest` and
  `obtain` for `ask` (`plugin_supply.SourcesSupply`, S63-95), so an upgrade of an `ask` that was installed
  from the image (its source is `offline`) finds it there too. An organisation that already has it (from the
  chart's default plugins) keeps its copy;
- the assistant is installed with the audience `["@members"]` (every person holding a role in the
  organisation, administrators included) and no owner group, and STARTED; when the deployment is regulated
  (`TRANIBOR_ASK_INSTALL_STOPPED=true`, `Settings.ask_install_stopped`) it is installed STOPPED:
  an administrator starts it when the organisation decides to;
- **an administrator's decision is final**: the first pass writes a marker (`settings.ask`), and once it is
  there the assistant is never installed again. A stop stays a stop, an uninstall stays an uninstall, through
  every restart and every upgrade of the platform;
- **the house assistant follows the core** (ADR 0352, S63-159, amending the ADR 0040 rule for `ask` alone): an
  `ask` that is the default install from `offline` and that no administrator HELD
  (`settings.ask.held_version`, set and released by `hold` on `POST /plugins/ask/upgrade`; who installed or
  upgraded it is irrelevant) is moved at
  every reconcile to the version the deployment supplies, when that is newer and of the same major. Same gate,
  same upgrade path as an administrator's (`plugin_installer.upgrade`), so its audience, overrides, started or
  stopped state and bindings stay; audited `assistant.house_upgraded`. Never a downgrade, never a held one,
  never an uninstalled one; a failure is logged and retried at the next start. The conversation suites of
  the agents' new revisions are played once this transaction, and the organisation's lock, are released
  (ADR 0355);
- an organisation where the plugin cannot be obtained (no offline directory, a refused signature) is logged
  and retried at the next start: no marker is written.
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified
from tranibor_core import utcnow
from tranibor_core.plugins import Plugin, PluginError
from tranibor_core.plugins.sources import SourceError
from tranibor_core.plugins.versions import Version, VersionError

from ..audit import record
from ..config import Settings, get_settings
from ..db.models import Organization
from ..errors import ApiError
from ..logging import get_logger
from ..rbac import SYSTEM
from ..schemas.assistants import AssistantInstall
from . import assistants
from . import plugin_installer as installer
from .assistant_access import MEMBERS
from .plugin_sources import assess_plugin, fetch_plugin
from .plugin_supply import (
    OFFLINE,
    PluginNotFoundError,
    PluginVersionUnsupportedError,
    bundled_config,
    plugin_supply,
)

log = get_logger(__name__)

PLUGIN = "ask"
ASSISTANT = "ask"
MARKER = "ask"
STOPPED_REASON = "this deployment installs the house assistant stopped"

INSTALLED = "installed"
DECIDED = "decided"  # the marker is there: an administrator's choice, left alone
UNAVAILABLE = "unavailable"
UPGRADED = "upgraded"  # the marker is there and the installation was moved to the version the core ships


def _lock_number(org_id: str) -> int:
    return int.from_bytes(hashlib.sha256(f"ask-install:{org_id}".encode()).digest()[:8], "big", signed=True)


@asynccontextmanager
async def _obtain(settings: Settings) -> AsyncIterator[Plugin | None]:
    """The plugin `ask`: the operator's copy when the deployment's supply carries it (it wins), else the
    image's bundled one, checked like any offline plugin (`plugins.lock`, content digest, core range).
    `None` when neither has it. Only `ask` is looked up in the bundled directory."""
    supply = plugin_supply(settings)
    version = await supply.latest(OFFLINE, PLUGIN)
    if version is not None:
        async with supply.obtain(OFFLINE, PLUGIN, version) as plugin:
            yield plugin
        return
    bundled = bundled_config(settings)
    if bundled is None:
        yield None
        return
    async with fetch_plugin(OFFLINE, PLUGIN, "*", config=bundled) as fetched:
        yield fetched.plugin


async def supplied_version_reaching_person(settings: Settings | None = None) -> str | None:
    """The version of `ask` this deployment would install now (`_obtain`), when its assistant declares
    `knowledge: [{reach: person}]` (S63-89): what an organisation holding an older Ask is told to upgrade to.
    None when the supply has no such version or the plugin cannot be obtained."""
    from .conversation_knowledge import declares_person_reach

    try:
        async with _obtain(settings or get_settings()) as plugin:
            if plugin is not None and declares_person_reach(plugin.assistants.get(ASSISTANT)):
                return plugin.version
    except (SourceError, PluginError, PluginNotFoundError, PluginVersionUnsupportedError, ApiError):
        return None
    return None


async def _ensure_plugin(session: AsyncSession, org_id: str, settings: Settings) -> bool:
    """The plugin is in the organisation: already, or taken from the offline directory, else from the image's
    bundled one, under the gate. A plugin that needs a second approval is not installed here (an
    administrator decides it)."""
    if await installer.installed_row(session, org_id, PLUGIN) is not None:
        return True
    try:
        async with _obtain(settings) as plugin:
            if plugin is None:
                return False
            if assess_plugin(plugin).needs_second_approval:
                log.warning("ask.install.needs_approval", org=org_id)
                return False
            async with session.begin_nested():
                await installer.install(session, org_id, plugin, OFFLINE, settings, None, default=True)
    except (SourceError, PluginError, PluginNotFoundError, PluginVersionUnsupportedError, ApiError) as exc:
        log.error("ask.install.plugin_failed", org=org_id, detail=str(getattr(exc, "detail", "") or exc))
        return False
    return True


def _held(row: Any, marker: dict[str, Any]) -> bool:
    """The platform does not own this installation: it is not the default install from `offline`, or an
    administrator held its version (`settings.ask.held_version`, ADR 0352). Who installed or upgraded it
    says nothing: a routine upgrade by an administrator is not a decision to stay on a version."""
    return not row.is_default or row.source != OFFLINE or bool(marker.get("held_version"))


async def set_hold(session: AsyncSession, org_id: str, version: str | None, principal: Any) -> None:
    """An administrator holds the version `ask` is on (`version`), or releases the hold (`None`)."""
    organisation = (await session.execute(select(Organization).where(Organization.id == org_id))).scalar_one()
    marker = dict((organisation.settings or {}).get(MARKER) or {})
    if version is None:
        marker.pop("held_version", None)
    else:
        marker["held_version"] = version
    organisation.settings = {**(organisation.settings or {}), MARKER: marker}
    flag_modified(organisation, "settings")
    await record(session, principal, "assistant.house_held" if version else "assistant.house_released",
                 org_id=org_id, target_type="assistant", target_id=ASSISTANT,
                 **({"version": version} if version else {}))  # fmt: skip


def _follows(current: str, supplied: str) -> bool:
    """`supplied` is newer than `current` within the same major version (a new major is its author's declared
    break: an administrator's gesture). Not a downgrade, not a version that cannot be read."""
    try:
        have, want = Version.parse(current), Version.parse(supplied)
    except VersionError:
        return False
    return want.major == have.major and have < want


async def _follow(session: AsyncSession, org_id: str, settings: Settings, marker: dict[str, Any]) -> str:
    """`UPGRADED` when the platform's own `ask` moved to the version the deployment supplies."""
    row = await installer.installed_row(session, org_id, PLUGIN)
    if row is None or _held(row, marker):
        return DECIDED
    houses = [i for i in await assistants.installations(session, org_id) if i.plugin == PLUGIN]
    if not houses:
        return DECIDED  # the assistant was uninstalled: the plugin stays where it was
    try:
        async with _obtain(settings) as plugin:
            if plugin is None or plugin.digest == row.digest or not _follows(row.version, plugin.version):
                return DECIDED
            if assess_plugin(plugin).needs_second_approval:
                log.warning("ask.upgrade.needs_approval", org=org_id)
                return DECIDED
            previous = row.version
            async with session.begin_nested():
                await installer.upgrade(session, org_id, row, plugin, settings, SYSTEM)
                for installation in houses:
                    await record(session, SYSTEM, "assistant.house_upgraded", org_id=org_id,
                                 target_type="assistant", target_id=installation.slug,
                                 previous_version=previous, version=plugin.version)  # fmt: skip
            return UPGRADED
    except (SourceError, PluginError, PluginNotFoundError, PluginVersionUnsupportedError, ApiError) as exc:
        log.error("ask.upgrade.failed", org=org_id, detail=str(getattr(exc, "detail", "") or exc))
        return DECIDED


async def reconcile_org(session: AsyncSession, org_id: str, settings: Settings | None = None) -> str:
    """Installs the house assistant in this organisation once, and keeps the platform's own copy at the
    version the core ships; `INSTALLED`, `UPGRADED`, `DECIDED` or `UNAVAILABLE`."""
    settings = settings or get_settings()
    if not settings.is_sqlite:
        await session.execute(text("SELECT pg_advisory_xact_lock(:n)"), {"n": _lock_number(org_id)})
    organisation = (await session.execute(select(Organization).where(Organization.id == org_id))).scalar_one()
    if MARKER in (organisation.settings or {}):
        return await _follow(session, org_id, settings, dict(organisation.settings[MARKER] or {}))
    if not await _ensure_plugin(session, org_id, settings):
        return UNAVAILABLE
    stopped = settings.ask_install_stopped
    async with session.begin_nested():
        row = await assistants.install(
            session,
            org_id,
            organisation.slug,
            AssistantInstall(plugin=PLUGIN, assistant=ASSISTANT, audience_groups=[MEMBERS]),
            SYSTEM,
        )
        if stopped:
            row.stopped_at, row.stopped_by, row.stopped_reason = utcnow(), SYSTEM.email, STOPPED_REASON
            await assistants.refresh(session, row)
        marker: dict[str, Any] = {"installed_at": utcnow().isoformat(), "started": not stopped}
        organisation.settings = {**(organisation.settings or {}), MARKER: marker}
        flag_modified(organisation, "settings")
        await record(session, SYSTEM, "assistant.house_installed", org_id=org_id, target_type="assistant",
                     target_id=row.slug, started=not stopped)  # fmt: skip
    return INSTALLED


async def reconcile_all(settings: Settings | None = None) -> list[tuple[str, str]]:
    """Every organisation, each in its own transaction (start-up): `(slug, outcome)`."""
    from ..db.session import session_scope

    settings = settings or get_settings()
    async with session_scope(orgs="*") as session:
        orgs = list(
            (
                await session.execute(select(Organization.id, Organization.slug).order_by(Organization.slug))
            ).all()
        )
    outcomes: list[tuple[str, str]] = []
    for org_id, slug in orgs:
        try:
            async with session_scope(orgs="*") as session:
                outcomes.append((slug, await reconcile_org(session, org_id, settings)))
        except Exception:
            log.exception("ask.install.failed", org=slug)
    log.info("ask.install.reconciled", outcomes=dict(outcomes))
    return outcomes


__all__ = [
    "ASSISTANT",
    "DECIDED",
    "INSTALLED",
    "MARKER",
    "PLUGIN",
    "UNAVAILABLE",
    "UPGRADED",
    "reconcile_all",
    "reconcile_org",
    "set_hold",
]
