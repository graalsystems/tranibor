# SPDX-License-Identifier: Apache-2.0
"""Where a source's data class comes from (ADR 0351 §2-3), and how one is changed.

The resolvers take rows and values already loaded and do no I/O: the check of S106-13 reads the rows it needs
once and asks these for the class of each source and the reason (`where`) that names it in a refusal.
`set_class` is the one writer of a source's administrator-set class; it audits.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from tranibor_core.data_classes import DEFAULT_CLASS, at_least, is_data_class, validate_class

from ..audit import record
from ..logging import get_logger
from ..rbac import Principal

log = get_logger("tranibor.data_classes")

#: The key a remote MCP server uses, in the `_meta` of a tool or of its `initialize` result, to say the class
#: of the data it serves (S106-24, ADR 0351 §2). Namespaced as the protocol asks of `_meta` keys.
META_KEY = "tranibor/data-class"

# Where an effective class comes from.
ADMINISTRATOR = "administrator"
DECLARED = "declared"
DEFAULT = "default"
CONNECTOR = "connector"
RESTRICTED = "restricted"
PROJECT = "project"


class _Connector(Protocol):
    data_class: str | None
    data_class_declared: str | None


class _Operation(Protocol):
    data_class: str | None
    data_class_declared: str | None


class _KnowledgeBase(Protocol):
    data_class: str | None
    restricted: bool


def default_class(settings: Mapping[str, Any] | None) -> str:
    """The organisation's default class: `settings["data_policy"]["default_class"]` (S106-12 writes it),
    else the core's. A value outside the scale is ignored, not trusted."""
    policy = (settings or {}).get("data_policy")
    value = policy.get("default_class") if isinstance(policy, Mapping) else None
    try:
        return validate_class(value) if value is not None else DEFAULT_CLASS
    except ValueError:
        return DEFAULT_CLASS


def declared_class_of(meta: object) -> str | None:
    """The class a server declares in a `_meta` object (`META_KEY`), or None.

    A server's word is a proposal: a missing key, a `_meta` that is not a mapping, a value of another type
    or outside the scale all give None and never fail a discovery. A key that is present and unusable is
    logged at debug level with its type only, never its content.

    Precedence at discovery (`connector_discovery.apply_listing`): for a plugin's server the descriptor's
    declared value wins (it is versioned and reviewed with the plugin) and `_meta` fills only what the
    descriptor leaves undeclared. In every case the administrator's `data_class` wins over both."""
    if not isinstance(meta, Mapping) or META_KEY not in meta:
        return None
    value = meta[META_KEY]
    if is_data_class(value):
        return str(value)
    log.debug("data_class.declared.ignored", value_type=type(value).__name__)
    return None


def connector_class(connector: _Connector, default: str) -> tuple[str, str]:
    """(effective class, where it comes from): the administrator's value, else the one its plugin's server
    declares, else the organisation's default (ADR 0351 §3: "the value an administrator sets wins, in either
    direction")."""
    if connector.data_class is not None:
        return validate_class(connector.data_class), ADMINISTRATOR
    if connector.data_class_declared is not None:
        return validate_class(connector.data_class_declared), DECLARED
    return validate_class(default), DEFAULT


def operation_class(operation: _Operation, connector: _Connector, default: str) -> tuple[str, str]:
    """(effective class, where it comes from) of one operation of `connector`.

    ADR 0351 §2: "each of its operations may have one (an operation more sensitive than its server says so)";
    §3: "The value an administrator sets wins, in either direction". So:
    - the administrator's value on the operation is the class, higher or lower than its connector's;
    - without it, the operation is its connector's class (administrator, declared or default);
    - a class the plugin *declares* for the operation can only say the operation is more sensitive than its
      server: it raises the connector's class and never lowers it. Only an administrator lowers.
    """
    if operation.data_class is not None:
        return validate_class(operation.data_class), ADMINISTRATOR
    of_connector, _ = connector_class(connector, default)
    if operation.data_class_declared is not None:
        declared = validate_class(operation.data_class_declared)
        if at_least(declared, of_connector) != of_connector:
            return declared, DECLARED
    return of_connector, CONNECTOR


def knowledge_base_class(base: _KnowledgeBase, default: str) -> tuple[str, str]:
    """(effective class, where it comes from) of a knowledge base: its own, else the default; a `restricted`
    base is at least `secret` whatever the administrator set (ADRs 0097 and 0114)."""
    own, where = (
        (validate_class(base.data_class), ADMINISTRATOR)
        if base.data_class is not None
        else (validate_class(default), DEFAULT)
    )
    if base.restricted and at_least(own, "secret") != own:
        return "secret", RESTRICTED
    return own, where


def project_floor(project_config: Mapping[str, Any] | None, default: str) -> tuple[str, str]:
    """(floor, where it comes from) of a project: its own `data_class` unless that is below the
    organisation's default, the lowest floor there is (ADR 0351 §3)."""
    own = (project_config or {}).get("data_class")
    if own is not None and at_least(validate_class(own), default) == validate_class(own):
        return validate_class(own), PROJECT
    return validate_class(default), DEFAULT


async def set_class(
    session: Any,
    principal: Principal,
    row: Any,
    value: str | None,
    *,
    action: str,
    org_id: str,
    target_type: str,
    **who: Any,
) -> bool:
    """Set `row.data_class` (None clears it) and audit `action` with the old and the new value. Returns
    whether it changed; a repeat writes nothing."""
    new = None if value is None else validate_class(value)
    old = row.data_class
    if old == new:
        return False
    row.data_class = new
    await record(
        session,
        principal,
        action,
        org_id=org_id,
        target_type=target_type,
        target_id=row.id,
        previous=old,
        data_class=new,
        **who,
    )
    return True
