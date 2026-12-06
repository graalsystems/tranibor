# SPDX-License-Identifier: Apache-2.0
"""What the console shows of an installed connector beyond its row (OR-1204-22).

Its description (the organisation's own, else its plugin's, else what its server said of itself), its
version, the address the platform calls it at, and how the platform signs in to it. Each is read from
the connector's declaration: nothing here calls the server.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import OrgConnector, OrgPlugin
from ..schemas.projects import ConnectorAuthMode
from .identity_exchange import SERVICE, USER_CONSENT, USER_EXCHANGE, supports_identity
from .mcp_gateway import GATEWAY_TYPE, OUTPOST_TYPE

#: The fields of `serverInfo` kept from a discovery: enough for a version and a description.
SERVER_INFO_FIELDS = ("name", "title", "version", "description", "websiteUrl")


def server_info_of(initialized: Any) -> dict[str, str] | None:
    """The part of an `initialize` answer worth keeping (`serverInfo`, SEP-973's title and description),
    each field a short text; `None` when the server said nothing usable."""
    raw = initialized.get("serverInfo") if isinstance(initialized, dict) else None
    if not isinstance(raw, dict):
        return None
    kept = {
        field: str(raw[field])[:500]
        for field in SERVER_INFO_FIELDS
        if isinstance(raw.get(field), str) and str(raw[field]).strip()
    }
    return kept or None


def auth_mode_of(instance: OrgConnector) -> ConnectorAuthMode:
    """How the platform signs in to the connector, read from its declaration."""
    if instance.type == GATEWAY_TYPE:
        return "gateway"
    if instance.type == OUTPOST_TYPE:
        return "outpost"
    if instance.plugin_server is not None:
        return "platform"
    if not supports_identity(instance, SERVICE):
        if supports_identity(instance, USER_CONSENT):
            return "oauth_per_person"
        if supports_identity(instance, USER_EXCHANGE):
            return "identity_exchange"
    config = instance.config or {}
    refs = instance.secret_refs or {}
    scheme = config.get("auth_scheme")
    if scheme == "oauth_client_credentials":
        return "oauth_client_credentials"
    if not refs:
        return "none"
    if scheme == "basic":
        return "basic"
    return "token"


def url_of(instance: OrgConnector) -> str | None:
    """The address the platform calls the connector at: its configured URL, or its plugin server's Service."""
    url = (instance.config or {}).get("url")
    if isinstance(url, str) and url:
        return url
    served = (instance.plugin_server or {}).get("url")
    return str(served) if isinstance(served, str) and served else None


def version_of(instance: OrgConnector) -> str | None:
    """The version the server announced at its last discovery, else its plugin's version."""
    announced = (instance.server_info or {}).get("version")
    if isinstance(announced, str) and announced:
        return announced
    plugin = (instance.plugin_server or {}).get("version")
    return str(plugin) if plugin else None


async def plugin_descriptions(session: AsyncSession, instances: Iterable[OrgConnector]) -> dict[str, str]:
    """The description each plugin's manifest gives, for the plugins these connectors' servers belong to."""
    by_org: dict[str, set[str]] = {}
    for instance in instances:
        plugin = (instance.plugin_server or {}).get("plugin")
        if instance.description is None and isinstance(plugin, str) and plugin:
            by_org.setdefault(instance.org_id, set()).add(plugin)
    found: dict[str, str] = {}
    for org_id, names in by_org.items():
        rows = await session.execute(
            select(OrgPlugin.name, OrgPlugin.manifest).where(
                OrgPlugin.org_id == org_id, OrgPlugin.name.in_(sorted(names))
            )
        )
        for name, manifest in rows:
            metadata = (manifest or {}).get("metadata") if isinstance(manifest, dict) else None
            text = metadata.get("description") if isinstance(metadata, dict) else None
            if isinstance(text, str) and text.strip():
                found[name] = text.strip()
    return found


DescriptionSource = Literal["organisation", "plugin", "server"]


def description_of(
    instance: OrgConnector, plugins: dict[str, str]
) -> tuple[str | None, DescriptionSource | None]:
    """(description, where it comes from): the organisation's own, else its plugin's, else its server's."""
    if instance.description:
        return instance.description, "organisation"
    plugin = (instance.plugin_server or {}).get("plugin")
    if isinstance(plugin, str) and plugin in plugins:
        return plugins[plugin], "plugin"
    told = (instance.server_info or {}).get("description")
    if isinstance(told, str) and told:
        return told, "server"
    return None, None
