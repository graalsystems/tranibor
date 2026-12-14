# SPDX-License-Identifier: Apache-2.0
"""Where a notice goes (ADR 0294 §3, §4): the destinations and rules of a project, and the organisation's own.

A destination names one of the ORGANISATION's connectors, available to the project, whose type reaches a
place (`NoticeSpec.place`), and the target that type asks for. Every rule that matches applies, and a
destination gets one notice however many rules name it. The organisation's own events follow the same shape,
kept in `organizations.settings["notices"]`.

A project that declares no destination keeps what it had: its own `notify` connector, with `notify.emails` or
`notify.slack_channel`, read as one destination, `DEFAULT`, that takes every event, provided something names
where it posts: the project, or the connector itself.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from jsonschema import Draft202012Validator
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters import spec_of
from tranibor_adapters.notices import NoticeSpec
from tranibor_contracts import ProjectConfig
from tranibor_contracts.project import NoticeDestination, NoticeRouting, NotifyConfig
from tranibor_core.notice_events import FINDING_RECORDED, Scope, matches, notice_events

from ..db.models import Connector, Organization, OrgConnector, Project
from ..errors import unprocessable
from .catalogue_rights import connector_enabled_for

#: The destination of a project that declares none: its own `notify` connector.
DEFAULT: Final = "default"
SETTING: Final = "notices"
_LEVELS: Final = ("low", "medium", "high", "critical")


@dataclass(frozen=True, slots=True)
class Route:
    """A destination that can be told now: its connector as stored, and the address there."""

    connector: Connector | OrgConnector
    address: str

    @property
    def secret_ref(self) -> str | None:
        return self.connector.secret_ref if isinstance(self.connector, Connector) else None


def routing_of_project(project: Project) -> NotifyConfig:
    return ProjectConfig.model_validate(project.config).notify


def routing_of_organisation(organisation: Organization) -> NoticeRouting:
    """The organisation's own; nothing when it declared none, or what it stored no longer reads."""
    try:
        return NoticeRouting.model_validate((organisation.settings or {}).get(SETTING) or {})
    except ValidationError:
        return NoticeRouting()


def destinations_for(routing: NoticeRouting, event: str, level: str | None) -> list[str]:
    """The destinations the rules choose for an event, each once, in the order they are declared. `level` is
    a finding's severity, which `min_severity` narrows; an event without one is not concerned."""
    chosen: set[str] = set()
    for rule in routing.rules:
        if not any(matches(pattern, event) for pattern in rule.events):
            continue
        floor = rule.min_severity
        if floor is not None and event == FINDING_RECORDED and _rank(level) < _rank(str(floor)):
            continue
        chosen.update(rule.to)
    return [destination.name for destination in routing.destinations if destination.name in chosen]


def _rank(level: str | None) -> int:
    return _LEVELS.index(level) if level in _LEVELS else -1


# ───────────────────────────────── a project that declares none ─────────────────


async def own_connector(session: AsyncSession, project_id: str) -> Connector | None:
    return (
        await session.execute(
            select(Connector).where(Connector.project_id == project_id, Connector.kind == "notify")
        )
    ).scalar_one_or_none()


async def _own_route(session: AsyncSession, project_id: str, notify: NotifyConfig) -> Route | None:
    connector = await own_connector(session, project_id)
    if connector is None:
        return None
    config, refs = dict(connector.config or {}), dict(connector.secret_refs or {})
    if connector.type == "email":
        address = ",".join(notify.emails)
        named = bool(address or config.get("to"))
    elif connector.type == "slack":
        address = notify.slack_channel or ""
        # An incoming webhook posts to the one channel it was made for.
        named = bool(address or config.get("channel") or "webhook_url" in refs or connector.secret_ref)
    else:  # a webhook, an extension's: where it posts is its own business
        address, named = notify.slack_channel or "", True
    return Route(connector, address) if named else None


async def has_own_route(session: AsyncSession, project: Project) -> bool:
    return await _own_route(session, project.id, routing_of_project(project)) is not None


# ───────────────────────────────── the organisation's connectors ────────────────


def place_of(connector: OrgConnector) -> NoticeSpec | None:
    """How the connector reaches a place, or `None` when its type reaches none."""
    spec = spec_of(connector.kind, connector.type)
    return spec.notifies if spec is not None and spec.notifies is not None and spec.notifies.address else None


async def connectors_for(
    session: AsyncSession, org_id: str, project: Project | None
) -> dict[str, OrgConnector]:
    """The organisation's connectors a destination may name, by name: those that reach a place and, for a
    project, that are available to it."""
    rows = (
        await session.execute(
            select(OrgConnector).where(OrgConnector.org_id == org_id).order_by(OrgConnector.name)
        )
    ).scalars()
    return {
        row.name: row
        for row in rows
        if place_of(row) is not None
        and (project is None or await connector_enabled_for(session, row, project))
    }


def _address(connector: OrgConnector, target: Mapping[str, Any]) -> str | None:
    """The address the target says; `None` when it is not one this type takes."""
    spec = place_of(connector)
    if spec is None or spec.place is None or spec.address is None:
        return None
    if not Draft202012Validator(dict(spec.place)).is_valid(dict(target)):
        return None
    return spec.address(target)


async def route_of(
    session: AsyncSession, organisation: Organization, project: Project | None, destination: str
) -> Route | None:
    """What a destination is NOW: withdrawn, or its connector no longer available, it is none."""
    routing: NoticeRouting
    if project is None:
        routing = routing_of_organisation(organisation)
    else:
        notify = routing_of_project(project)
        if not notify.destinations:
            return await _own_route(session, project.id, notify) if destination == DEFAULT else None
        routing = notify
    declared = next((d for d in routing.destinations if d.name == destination), None)
    if declared is None:
        return None
    connector = (await connectors_for(session, organisation.id, project)).get(declared.connector)
    address = _address(connector, declared.target) if connector is not None else None
    return Route(connector, address) if connector is not None and address is not None else None


# ───────────────────────────────── saving ───────────────────────────────────────


async def require_valid(
    session: AsyncSession,
    org_id: str,
    project: Project | None,
    routing: NoticeRouting,
    before: NoticeRouting | None = None,
) -> None:
    """422 for a connector the project may not use, a target its type does not take, or an event nobody
    declares. What was already saved and has since stopped being valid (`before`) may be saved again: another
    part of the settings is not held hostage by a connector an administrator withdrew."""
    kept = {d.name: d for d in before.destinations} if before is not None else {}
    changed = [d for d in routing.destinations if kept.get(d.name) != d]
    connectors = await connectors_for(session, org_id, project) if changed else {}
    for destination in changed:
        _require_destination(destination, connectors)
    scope: Scope = "organisation" if project is None else "project"
    declared = [event.name for event in notice_events(scope)]
    known = {pattern for rule in before.rules for pattern in rule.events} if before is not None else set()
    for pattern in {pattern for rule in routing.rules for pattern in rule.events} - known:
        if not any(matches(pattern, name) for name in declared):
            raise unprocessable(f"`{pattern}` names no event: {', '.join(declared)}")


def _require_destination(destination: NoticeDestination, connectors: dict[str, OrgConnector]) -> None:
    connector = connectors.get(destination.connector)
    if connector is None:
        raise unprocessable(
            f"destination `{destination.name}`: `{destination.connector}` is not a connector of the "
            "organisation that posts to a place and is available here"
        )
    spec = place_of(connector)
    if spec is None or spec.place is None:  # `connectors_for` left none
        return
    for error in Draft202012Validator(dict(spec.place)).iter_errors(destination.target):
        field = ".".join(str(part) for part in error.path) or "target"
        raise unprocessable(f"destination `{destination.name}`: {field}: {error.message}"[:500])
    if spec.needs and spec.needs not in (connector.secret_refs or {}):
        raise unprocessable(f"destination `{destination.name}`: `{connector.name}` has no `{spec.needs}`")
