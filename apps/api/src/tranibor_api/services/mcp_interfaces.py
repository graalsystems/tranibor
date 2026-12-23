# SPDX-License-Identifier: Apache-2.0
"""What a server says of its own interfaces (MCP Apps, SEP-1865, ADR 0353), read as data, and what the
organisation lets them reach. Pure functions: no session, no call.

- A tool announces its interface in `_meta.ui`: `resourceUri`, a `ui://` resource, and `visibility`, who may
  call the tool: the `model`, the server's own `app`, or both (the default). The flat
  `_meta["ui/resourceUri"]` of the drafts is read too.
- A resource announces in `_meta.ui.csp` the domains its page loads from and calls. The administrator approves
  domains on the connector (`config.interface_domains`): what a page gets is the intersection, never more, and
  what it asked for and does not get is said (`InterfaceSources.missing`).
- Nothing is shown until an administrator turned the connector's interfaces on (`config.interfaces`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any, Final

from tranibor_adapters.specs import INTERFACE_DOMAIN_PATTERN, MAX_INTERFACE_DOMAINS

from ..content.interface_sources import InterfaceSources

MODEL: Final = "model"
APP: Final = "app"
MAX_URI_CHARS: Final = 1000
_DOMAIN = re.compile(INTERFACE_DOMAIN_PATTERN)


def interface_of(meta: Any) -> dict[str, Any] | None:
    """What a tool's `_meta` says of its interface, kept on its operation: `{resource_uri, visibility}`, or
    `None` for a tool that has none and is the model's to call."""
    if not isinstance(meta, Mapping):
        return None
    told = meta.get("ui")
    ui: Mapping[str, Any] = told if isinstance(told, Mapping) else {}
    uri = ui.get("resourceUri", meta.get("ui/resourceUri"))
    kept: dict[str, Any] = {}
    if isinstance(uri, str) and uri.startswith("ui://") and len(uri) <= MAX_URI_CHARS:
        kept["resource_uri"] = uri
    visibility = ui.get("visibility")
    if isinstance(visibility, list):
        named = sorted({MODEL, APP}.intersection(v for v in visibility if isinstance(v, str)))
        if named != [APP, MODEL]:  # both is the default: nothing to keep
            kept["visibility"] = named
    return kept or None


def _visible_to(interface: Any, who: str) -> bool:
    visibility = interface.get("visibility") if isinstance(interface, Mapping) else None
    return visibility is None or who in visibility


def for_the_model(interface: Any) -> bool:
    """Whether a model may be offered the tool: not one the server reserves to its interface."""
    return _visible_to(interface, MODEL)


def for_the_interface(interface: Any) -> bool:
    """Whether the server's interface may call the tool."""
    return _visible_to(interface, APP)


def interfaces_on(connector: Any) -> bool:
    return (getattr(connector, "config", None) or {}).get("interfaces") is True


def shows_interface(connector: Any, operation: Any) -> bool:
    """Whether a call of `operation` opens an interface: it has one, and the connector's are turned on."""
    interface = getattr(operation, "interface", None)
    return interfaces_on(connector) and isinstance(interface, Mapping) and bool(interface.get("resource_uri"))


def _covered(domain: str, approved: Iterable[str]) -> bool:
    """`domain` is one of the approved ones, or under an approved wildcard. A wildcard asked for is covered by
    itself or by a wider one, never by a host."""
    host = domain.removeprefix("https://")
    for each in approved:
        if each == domain:
            return True
        if each.startswith("https://*.") and host.removeprefix("*.").endswith(each.removeprefix("https://*")):
            return True
    return False


def _asked(csp: Mapping[str, Any], key: str) -> list[str]:
    told = csp.get(key)
    return [d.lower().rstrip("/") for d in told if isinstance(d, str)] if isinstance(told, list) else []


def sources_of(resource_meta: Any, connector: Any) -> InterfaceSources:
    """What the page of a resource gets, from its `_meta` and from what the connector's administrator approved
    now. A domain that no policy can name is never granted: it is among the missing ones when it is short
    enough to be read."""
    ui = resource_meta.get("ui") if isinstance(resource_meta, Mapping) else None
    told = ui.get("csp") if isinstance(ui, Mapping) else None
    csp: Mapping[str, Any] = told if isinstance(told, Mapping) else {}
    config = getattr(connector, "config", None) or {}
    approved = [
        d for d in config.get("interface_domains") or [] if isinstance(d, str) and _DOMAIN.fullmatch(d)
    ]
    missing: list[str] = []

    def granted(key: str, *, sockets: bool = False) -> tuple[str, ...]:
        kept: list[str] = []
        for domain in _asked(csp, key):
            secure = domain.replace("wss://", "https://", 1) if sockets else domain
            if _DOMAIN.fullmatch(secure) and _covered(secure, approved):
                if domain not in kept and len(kept) < MAX_INTERFACE_DOMAINS:
                    kept.append(domain)
            elif domain not in missing and len(domain) <= 260 and len(missing) < MAX_INTERFACE_DOMAINS:
                missing.append(domain)
        return tuple(kept)

    return InterfaceSources(
        connect=granted("connectDomains", sockets=True),
        resource=granted("resourceDomains"),
        frame=granted("frameDomains"),
        missing=tuple(missing),
    )


def has_border(resource_meta: Any) -> bool:
    """`prefersBorder`: false only when the server says so."""
    ui = resource_meta.get("ui") if isinstance(resource_meta, Mapping) else None
    return not (isinstance(ui, Mapping) and ui.get("prefersBorder") is False)
