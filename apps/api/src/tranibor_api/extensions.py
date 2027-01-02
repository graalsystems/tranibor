# SPDX-License-Identifier: Apache-2.0
"""The routes an extension adds to the API, without forking `main.py`.

An extension (a `tranibor.plugins` entry-point package, loaded by the adapters' extension loader)
could already register a connector, a guarantee, declare an edition or a group mapper. It could not
**serve** anything: `create_app()` only included its own routers. Any feature that needs a route (an
organisation's life cycle, an in-house integration) therefore asked for a patch of the core.

The extension calls `declare_router(router)` from its `register()`; `create_app()` includes it under
`/api/v1`, **after** the core's. The authentication and permission dependencies stay the ones the
router declares itself, as for any core router.

**A route of the extension that overlaps a core route (same path, same method) stops the start.**
Starlette serves the first route that matches: the extension would be ignored without a word, or, if
the order ever changed, would silently replace a core route, an authentication route included. A
replacement is not an addition; it is asked for through a named seam, like the group mapper.

The French names this module had before 0.21 (`greffons.py`, `declarer_un_routeur`...) were removed
in 0.24.0 (S45-49); `docs/deployment.md` ("Upgrading to 0.24") lists their replacements.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import APIRouter
from fastapi.routing import APIRoute, APIWebSocketRoute

from .turn_checks import withdraw_turn_checks

_ROUTERS: list[APIRouter] = []


def declare_router(router: APIRouter) -> None:
    """Called by an extension when it loads. The core never calls it."""
    if not isinstance(router, APIRouter):
        raise TypeError(f"a FastAPI router is expected, not {type(router).__name__}")
    if router not in _ROUTERS:
        _ROUTERS.append(router)


def declared_routers() -> tuple[APIRouter, ...]:
    return tuple(_ROUTERS)


def signatures(router: APIRouter, prefix: str = "") -> set[tuple[str, str]]:
    """{(method, path)} served by a router, prefix included.

    A NESTED router (`include_router` inside the router) is refused rather than skipped: FastAPI
    only exposes it through a private object, and a route one cannot see is a route one cannot
    guarantee overlaps nothing.
    """
    served: set[tuple[str, str]] = set()
    for route in router.routes:
        if isinstance(route, APIWebSocketRoute):  # a socket is served on its path, like a method
            served.add(("WEBSOCKET", prefix + route.path))
            continue
        if not isinstance(route, APIRoute):
            raise TypeError(
                f"route {type(route).__name__} in an extension router: only direct routes "
                "(`@router.get`, `@router.post`...) are supported, not a nested router."
            )
        for method in route.methods or ():
            served.add((method, prefix + route.path))
    return served


def reset() -> None:
    """For tests: no extension router, no gesture check, no tool, no section, no template installer."""
    _ROUTERS.clear()
    _TOOL_PROVIDERS.clear()
    _HUMAN_TOOL_PROVIDERS.clear()
    _SECTIONS.clear()
    _INSTALLERS.clear()
    _THEME_PROVIDER.clear()
    _APP_THEME_PROVIDER.clear()
    _EXPORT_TEMPLATE_PROVIDER.clear()
    _KEPT_ARTIFACT_RETENTION.clear()
    _READINESS_ITEMS.clear()
    _INBOUND_HOOKS.clear()
    _AUDIT_DESTINATIONS.clear()
    _NOTICE_KINDS.clear()
    _APP_QUESTIONS.clear()
    reset_gesture_checks()
    withdraw_turn_checks()


# ───────────────────────────── administration sections ─────────────────────────────
#
# An extension that serves administration routes (the enterprise edition: organisations, SAML, SCIM,
# sessions) has no screen of its own. It declares its sections as DATA (a manifest: form, table,
# action, secret shown once), and the console renders them with its own blocks: no extension code
# runs in the page that carries the session and the decisions (ADR 0032). `create_app()` validates
# each manifest and checks that each of its paths is served.

_SECTIONS: list[dict[str, Any]] = []

# What the core's section manifests support, so an extension detects a feature without parsing versions
# (S42-02). `block_permission`: a block may carry its own `permission`. `asset_upload` (S42-13): a form
# property of `format: "asset"` uploads its file to its `x-upload` path. `section_icon` (S42-15): a
# section may name its navigation icon from the schema's closed `icon` vocabulary. `theme_preview`
# (S91-31b): a `preview` block draws a mock of the console in light and dark from tokens it is given.
# `table_list` (OR-1204A, ADR 0265): a `table` block is a list with search, pages and sortable columns, whose
# rows open a page of their own; it may declare its `create` gesture (a Create button opening a page of its
# own) and its `bulk_actions` (gestures on the ticked rows, never `reauth`). `form_facts` (#2955): a `form`
# block may declare `facts`, read-only values its `read` returns (never written back). `form_excludes`
# (#2956): a `form` block may name, in `excludes`, the other forms of its section it cannot coexist with.
# `section_page` (S95-18): a section may name, in `page`, the page of the core it completes and is drawn on.
# `section_texts` (S95-18): a section may carry its own words in the console's other languages, in `texts`.
# `asset_details` (S95-21): a property of `format: "asset"` may declare `x-details` (a GET path that describes
# its current file: name, size, media type, when and by whom it was uploaded) and `x-download` (a GET path
# that answers the file's bytes), each with `{org}` and `{ref}` filled in by the console; the console sends
# the chosen file's name in an `X-File-Name` header (UTF-8, percent-encoded) when it uploads.
# `action_prefill`: a row action may declare `prefill`, the parameters that start with the row's values.
# `action_when`: a row action may declare `when`, the value of the row it applies to.
# `option_permission`: a choice of a `oneOf`/`anyOf` may carry `x-permission`, and is served only to a
# caller who holds it.
# `fact_tone`: a fact may declare `tone`, which draws its value as a badge (`warn`, `danger`...).
# `link_format`: a fact or a column may be of `format: "link"`, an address opened in a new tab.
SECTION_FEATURES: frozenset[str] = frozenset(
    {
        "block_permission",
        "asset_upload",
        "section_icon",
        "theme_preview",
        "table_list",
        "form_facts",
        "form_excludes",
        "section_page",
        "section_texts",
        "asset_details",
        "option_permission",
        "action_when",
        "action_prefill",
        "fact_tone",
        "link_format",
    }
)

#: The identity functions the core serves itself since ADR 0170, so that an extension that used to provide
#: them detects it by announcement, never by version: `approval_freshness` (the organisation's demand for
#: a recent authentication to approve, `GET|PUT /orgs/{org}/security`), `session_revocation` (an
#: administrator ends a member's sessions, `revoke_user_sessions`), `saml` (an identity provider per
#: organisation, `PUT /orgs/{org}/saml` and `/saml/{org}/{login,acs,metadata}`). An extension that serves
#: the same route would stop the start (overlap check): it asks this set first.
IDENTITY_FEATURES: frozenset[str] = frozenset({"approval_freshness", "session_revocation", "saml"})

#: The formats an export template provider (`declare_export_template_provider`) may be asked for: the
#: `format` it receives is one of these, and the core dresses that format's export with the file it returns.
#: An extension that stores templates reads this set to know which formats to offer, never a version:
#: `xlsx` joined `pptx` and `docx` with S95-22.
EXPORT_TEMPLATE_FORMATS: frozenset[str] = frozenset({"docx", "pptx", "xlsx"})


def declare_admin_section(manifest: dict[str, Any]) -> None:
    """Called by an extension when it loads; the validation happens when the API starts."""
    import copy

    if not isinstance(manifest, dict):
        raise TypeError(f"a manifest is an object, not {type(manifest).__name__}")
    for section in _SECTIONS:
        if section.get("id") != manifest.get("id"):
            continue
        # The same extension loaded twice (by the orchestrator the API imports, then by
        # `create_app()`) declares the same section again: nothing to redo, as for a router. ANOTHER
        # section under the same identifier would hide one.
        if section == manifest:
            return
        # The message is pinned by tests that stay unchanged until their own story.
        raise ValueError(f"section d'administration déclarée deux fois : {manifest.get('id')}")  # lang: fr-ok
    _SECTIONS.append(copy.deepcopy(manifest))


def declared_sections() -> tuple[dict[str, Any], ...]:
    return tuple(_SECTIONS)


#: The paths a `format: "asset"` property may declare, with the method the console calls each with:
#: the upload (S42-13), then what describes and what serves the file in place (S95-21).
_ASSET_PATHS: tuple[tuple[str, str], ...] = (
    ("x-upload", "POST"),
    ("x-details", "GET"),
    ("x-download", "GET"),
)


def _asset_paths(schema: Any) -> list[tuple[str, str]]:
    """The paths of a form schema's `format: "asset"` properties: `x-upload` (POST, S42-13), `x-details` and
    `x-download` (GET, S95-21)."""
    if not isinstance(schema, dict):
        return []
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return []
    return [
        (method, str(prop[key]))
        for prop in properties.values()
        if isinstance(prop, dict) and prop.get("format") == "asset"
        for key, method in _ASSET_PATHS
        if key in prop
    ]


def section_paths(manifest: dict[str, Any]) -> list[tuple[str, str]]:
    """{(method, path)} a section calls: the console calls no other."""
    paths: list[tuple[str, str]] = []

    def action(block: dict[str, Any], default: str = "POST") -> None:
        paths.append((str(block.get("method") or default), str(block["path"])))

    for block in manifest.get("blocks", []):
        kind = block.get("kind")
        if kind == "form":
            paths.append(("GET", str(block["read"])))
            paths.append((str(block.get("write_method") or "PUT"), str(block["write"])))
            paths.extend(_asset_paths(block.get("schema")))
        elif kind in {"table", "preview"}:
            paths.append(("GET", str(block["list"])))
            # A preview has none of these; a table's creation and bulk gestures are served as its row actions.
            for row in [*block.get("row_actions", []), *block.get("bulk_actions", [])]:
                action(row)
            if "create" in block:
                action(block["create"])
        elif kind in {"action", "secret_once"}:
            action(block)
    return paths


# ───────────────────────────── tools of the runs ─────────────────────────────
#
# The tool catalogue (`catalogue.py`) describes third-party APIs, declared by the deployment in a
# file. An extension can have its own, which depend on the run's PROJECT and not on the deployment:
# the tools a plugin generates from what a project declares, for example. They go through the same path as the
# catalogue's: `GET /internal/runs/{id}/tools` announces them to the agent's `choregos-tools` MCP
# server, `POST /internal/runs/{id}/tools/{name}` calls them under the same per-run call ceiling,
# with the same cost ledger line and the same event. The run token stays the only authentication: the
# provider receives the run and its project, already verified, never the token.


@dataclass(frozen=True)
class ToolProvider:
    """`list_tools(session, run, project)` returns tools in the MCP format (`name`, `description`,
    `inputSchema`); `call_tool(session, run, project, name, arguments)` returns `(HTTP code, body)`.
    A code of 400 or more is an answer the agent reads, not a failure.

    A listed tool may carry `result_max_bytes` (an integer of at least 1024): how much of its answer the agent
    reads, as a catalogue entry declares it (S40-17b); the agent is never shown it. It may carry
    `x-tranibor-access` (the former `x-choregos-access` is refused since 0.34.0): `read`, `write` or
    `approval` (a call
    proposes what a person decides), which the run's tool list announces (ADR 0122); without it, a tool
    annotated `readOnlyHint: true` is a read and any other a write.

    `call_tool` is handed the request's session with no transaction open (#1354): the request holds no
    pooled connection while the extension works. What it reads or writes begins a transaction under the
    run token's scope, kept with the call's ledger line; a provider that reads first and then calls out
    wraps that call in `tranibor_api.db.session.outside_the_transaction(session)`, or it holds a
    connection for as long as its call takes."""

    list_tools: Any
    call_tool: Any


_TOOL_PROVIDERS: dict[str, ToolProvider] = {}


def declare_tool_provider(name: str, list_tools: Any, call_tool: Any) -> None:
    """Called by an extension when it loads. Two extensions do not declare the same name."""
    provider = ToolProvider(list_tools, call_tool)
    if name in _TOOL_PROVIDERS and _TOOL_PROVIDERS[name] != provider:
        raise ValueError(f"tool provider “{name}” already declared")
    _TOOL_PROVIDERS[name] = provider


def tool_providers() -> dict[str, ToolProvider]:
    return dict(_TOOL_PROVIDERS)


# ───────────────────────────── tools served to humans, through the MCP door ─────────────────────────────


@dataclass(frozen=True)
class HumanToolProvider:
    """The tools an extension serves at the MCP door of external clients (ADR 0030), with the rights
    of the HUMAN who minted the token, never those of a platform agent.

    - `list_tools(session, principal, project, org)` returns tools in the MCP format (`name`,
      `description`, `inputSchema`), plus `write: bool`: a write tool is only announced to an
      `mcp:write` token;
    - `call_tool(session, principal, project, org, name, arguments)` returns `(HTTP code, body)`; a
      code >= 400 is a refusal the model reads;
    - `pending(session, principal, project, org)`, optional, returns what waits for a human decision:
      `[{key, title, kind, question, requested_at, can_decide, decision_path}]`, where
      `decision_path` is the console path where the decision is taken.

    An extension's tool never takes the name of a core tool: the gate would discard it.
    """

    list_tools: Any
    call_tool: Any
    pending: Any = None


_HUMAN_TOOL_PROVIDERS: dict[str, HumanToolProvider] = {}


def declare_human_tools(name: str, list_tools: Any, call_tool: Any, pending: Any = None) -> None:
    """Called by an extension when it loads. Two extensions do not declare the same name."""
    provider = HumanToolProvider(list_tools, call_tool, pending)
    if name in _HUMAN_TOOL_PROVIDERS and _HUMAN_TOOL_PROVIDERS[name] != provider:
        raise ValueError(f"human tool provider “{name}” already declared")
    _HUMAN_TOOL_PROVIDERS[name] = provider


def human_tool_providers() -> dict[str, HumanToolProvider]:
    return dict(_HUMAN_TOOL_PROVIDERS)


# ───────────────────────────── what a template ships to an extension ─────────────────────────────
#
# A template ships workflows, a policy, agents and skills: the core knows how to install them. It can
# also ship what only an extension understands:
# `defaults.extensions: {<installer>: <template folder>}`. When the project is born, the core reads
# the folder (never leaving it, no symbolic link) and hands it to the installer declared under that
# name, in the transaction that creates the project: a refusal of the installer (`HTTPException`)
# fails the birth, like an invalid workflow. Without an installer (the extension is not there, or not
# active) the project is born without, and the audit log says so (S20-09).

_INSTALLERS: dict[str, Any] = {}


def declare_template_installer(name: str, installer: Any) -> None:
    """`installer(session, project, files, author)`, asynchronous, returns what it installed (an
    object the audit keeps); `files`: path relative to the folder -> text. Two extensions do not
    declare the same name."""
    if name in _INSTALLERS and _INSTALLERS[name] is not installer:
        # The message is pinned by tests that stay unchanged until their own story.
        raise ValueError(f"installateur de gabarit « {name} » déjà déclaré")  # lang: fr-ok
    _INSTALLERS[name] = installer


def template_installers() -> dict[str, Any]:
    return dict(_INSTALLERS)


# ───────────────────────────── checks of human gestures ─────────────────────────────
#
# Some human gestures carry an operating rule the core does not know: a ceiling of projects per
# organisation, a FRESH authentication to approve a production release. An extension declares a
# check, played by the route BEFORE it acts, after the core's permissions, which stay the first
# judges: a check can only refuse more.

#: The gestures that can be checked, and what the route passes in `target`.
GESTURES = {
    "project.create": "slug of the project to create",
    "workitem.decision": "work item, transition, kind of the request and of the decision",
    # No route plays it since the release train went (ADR 0302): the name stays, so that an installed
    # extension that declares a check on it still starts.
    "release.approve": "release, environment",
    # Releasing an agent revision to production or to a canary share (S40-02, ADR 0071).
    "agent.release": "agent, channel, version, kind",
    # Sharing a person's artifact, or naming who a workflow publishes one to (S95-17, ADR 0295 §15).
    "artifact.share": "subject_type (user, group, project, org), subject",
    # A customer made of an app, before anything of it is written (S112-67, ADR 0396).
    "app.install": "app (plugin/app), project (its slug)",
    # Customers moved to a version: at the start of a rollout and when a waiting one is continued. A dry run
    # moves nobody and stopping only holds back: neither is asked.
    "app.rollout": "app (plugin/app), version, customers (how many it moves)",
    # A person gains a role on a project, by any way (`services.project_roles`). A role that goes down or
    # away is never asked.
    # `reason`: created, invited, team, changed or directory.
    "project.role.grant": "project, address, role, customer, reason",
    # An invitation to an app, before it is written. `first`: nobody has ever had a grant on this customer.
    "app.person.invite": "app (the customer's slug), address, role, first",
}


@dataclass(frozen=True)
class GestureRequest:
    gesture: str
    org: str
    principal: Any
    target: dict[str, Any] = field(default_factory=dict)


_NATURES = {"forbidden", "conflict", "reauth"}


class GestureRefused(Exception):  # noqa: N818 - a decision, not an error
    """`nature` picks the answer: `forbidden` (403), `conflict` (409), `reauth` (401: sign in again
    with `GET /api/v1/auth/login?reauth=1`, or a personal installation's door's way, `freshness.reauth_for`,
    then the gesture)."""

    def __init__(self, reason: str, nature: str = "forbidden") -> None:
        if nature not in _NATURES:
            raise ValueError(f"unknown nature: {nature!r}")
        super().__init__(reason)
        self.nature = nature


_GESTURE_CHECKS: dict[str, dict[str, Any]] = {gesture: {} for gesture in GESTURES}


def declare_gesture_check(gesture: str, name: str, function: Any) -> None:
    """`function(db_session, request)`, sync or async; raises `GestureRefused` to refuse. Any other
    exception goes up: a check that is down is not an authorisation."""
    if gesture not in GESTURES:
        # The message is pinned by tests that stay unchanged until their own story.
        raise ValueError(f"geste inconnu : {gesture!r} (connus : {sorted(GESTURES)})")  # lang: fr-ok
    _GESTURE_CHECKS[gesture][name] = function


async def check_gesture(session: Any, request: GestureRequest) -> None:
    """Called by the core's routes. Turns the first refusal into an HTTP answer, prefixed by the name."""
    import inspect

    from .errors import conflict, forbidden, unauthorized
    from .freshness import reauth_for

    # The core's own check comes first: an extension can only refuse more (ADR 0170).
    await _approval_freshness(session, request)
    for name, function in _GESTURE_CHECKS[request.gesture].items():
        try:
            result = function(session, request)
            if inspect.isawaitable(result):
                await result
        except GestureRefused as refusal:
            reason = f"{name}: {refusal}"
            if refusal.nature == "conflict":
                raise conflict(reason) from refusal
            if refusal.nature == "reauth":
                again = reauth_for(request.principal)
                raise unauthorized(f"{reason} — sign in again ({again})") from refusal
            raise forbidden(reason) from refusal


async def _approval_freshness(session: Any, request: GestureRequest) -> None:
    """The organisation's demand for a recent authentication to approve (ADR 0170)."""
    from sqlalchemy import select

    from .approval_freshness import is_approval, stale_reason
    from .db.models import Organization
    from .errors import unauthorized
    from .freshness import reauth_for

    if not is_approval(request.gesture, request.target):
        return
    organisation = (
        await session.execute(select(Organization).where(Organization.slug == request.org))
    ).scalar_one_or_none()
    if organisation is None:
        return
    reason = stale_reason(organisation, getattr(request.principal, "authenticated_at", None), request.org)
    if reason is not None:
        # On a personal installation, the request's door's way (ADR 0242 §4): a passkey through the relay.
        again = reauth_for(request.principal)
        raise unauthorized(f"approval_freshness: {reason} — sign in again ({again})")


def reset_gesture_checks() -> None:
    for checks in _GESTURE_CHECKS.values():
        checks.clear()


# ───────────────────────────── the theme provider (S39-03, ADR 0064) ─────────────────────────────
#
# The community edition serves its default theme. An extension that customises the look declares ONE
# provider: `provider(session, org) -> dict | None` (sync or async), where `org` is the slug the
# console asked for, or None for the instance. The core validates whatever it returns against the
# contract and the console's contrast budget (`tranibor_api.theme`); an invalid theme is replaced by
# the default, never served.

_THEME_PROVIDER: list[Any] = []


def declare_theme_provider(provider: Any) -> None:
    """Called by an extension when it loads. A second declaration stops the start: two extensions
    deciding the look of the same console would be a silent last-one-wins."""
    if not callable(provider):
        raise TypeError("a theme provider is a callable (session, org) -> dict | None")
    if _THEME_PROVIDER and _THEME_PROVIDER[0] is not provider:
        raise RuntimeError("a theme provider is already declared; only one is allowed")
    if not _THEME_PROVIDER:
        _THEME_PROVIDER.append(provider)


def theme_provider() -> Any | None:
    return _THEME_PROVIDER[0] if _THEME_PROVIDER else None


#: The look of the apps an organisation runs for its customers, when it is not its console's (S112-67).
_APP_THEME_PROVIDER: list[Any] = []


def declare_app_theme_provider(provider: Any) -> None:
    """Called by an extension when it loads: `provider(session, org) -> dict | None`, on the terms of
    `declare_theme_provider`, asked for the apps of `org` in place of it. None: the platform's own look, never
    the console's. Without one, an app takes the theme of its organisation's console."""
    if not callable(provider):
        raise TypeError("an app theme provider is a callable (session, org) -> dict | None")
    if _APP_THEME_PROVIDER and _APP_THEME_PROVIDER[0] is not provider:
        raise RuntimeError("an app theme provider is already declared; only one is allowed")
    if not _APP_THEME_PROVIDER:
        _APP_THEME_PROVIDER.append(provider)


def app_theme_provider() -> Any | None:
    """What gives an app its organisation's look: the extension's own provider, else the console's."""
    return _APP_THEME_PROVIDER[0] if _APP_THEME_PROVIDER else theme_provider()


# ───────────────────────────── the export template provider (S95-17, ADR 0295 §15) ───────────────
#
# An artifact is exported to a presentation or a document in the platform's own plain design, with the
# theme's accent. An extension that holds an organisation's design declares ONE provider:
# `provider(session, org, format) -> bytes | None` (sync or async), where `org` is the organisation's slug and
# `format` is one of `EXPORT_TEMPLATE_FORMATS`; None keeps the plain design. What it stores has passed
# `documents.template.check_in_child`.

_EXPORT_TEMPLATE_PROVIDER: list[Any] = []


def declare_export_template_provider(provider: Any) -> None:
    """Called by an extension when it loads. A second declaration stops the start, as for the theme."""
    if not callable(provider):
        raise TypeError("an export template provider is a callable (session, org, format) -> bytes | None")
    if _EXPORT_TEMPLATE_PROVIDER and _EXPORT_TEMPLATE_PROVIDER[0] is not provider:
        raise RuntimeError("an export template provider is already declared; only one is allowed")
    if not _EXPORT_TEMPLATE_PROVIDER:
        _EXPORT_TEMPLATE_PROVIDER.append(provider)


def export_template_provider() -> Any | None:
    return _EXPORT_TEMPLATE_PROVIDER[0] if _EXPORT_TEMPLATE_PROVIDER else None


# ───────────────────────────── how long a kept artifact is kept (S95-17, ADR 0295 §15) ──────────
#
# A person's artifact that they kept lives until they erase it. An extension that holds an organisation's
# retention declares ONE provider: `provider(session, org) -> int | None` (sync or async), the days after
# which the daily pass erases a kept artifact nobody wrote, published or kept again; None keeps them. The
# core erases (`person_artifacts.purge_kept`), and never sooner than `KEPT_AT_LEAST_DAYS`.

_KEPT_ARTIFACT_RETENTION: list[Any] = []


def declare_kept_artifact_retention(provider: Any) -> None:
    """Called by an extension when it loads. A second declaration stops the start, as for the theme."""
    if not callable(provider):
        raise TypeError("a kept artifact retention is a callable (session, org) -> int | None")
    if _KEPT_ARTIFACT_RETENTION and _KEPT_ARTIFACT_RETENTION[0] is not provider:
        raise RuntimeError("a kept artifact retention is already declared; only one is allowed")
    if not _KEPT_ARTIFACT_RETENTION:
        _KEPT_ARTIFACT_RETENTION.append(provider)


def kept_artifact_retention() -> Any | None:
    return _KEPT_ARTIFACT_RETENTION[0] if _KEPT_ARTIFACT_RETENTION else None


# ───────────────────────────── readiness items ─────────────────────────────
#
# A project's readiness (`services/readiness.py`) is a list of items, each computed from the project's
# facts. An extension adds the items its trade asks (the `software-delivery` plugin's repository: a URL and
# a measured test command, when a workflow needs its source control, ADR 0181 round D):
# `function(facts) -> list[ReadinessItem]`, evaluated with the core's, after the connectors' items.

#: name -> (plugin, function), in the order the extensions declared them.
_READINESS_ITEMS: dict[str, tuple[str, Any]] = {}


def declare_readiness_item(name: str, function: Any, *, plugin: str) -> None:
    """Called by an extension when it loads. Idempotent for the same plugin; another plugin's name stops
    the start."""
    if not callable(function):
        raise TypeError("a readiness item is a callable (facts) -> list[ReadinessItem]")
    known = _READINESS_ITEMS.get(name)
    if known is not None and known[0] != plugin:
        raise RuntimeError(f"the readiness item `{name}` is already declared by the plugin `{known[0]}`")
    _READINESS_ITEMS[name] = (plugin, function)


def readiness_items() -> tuple[Any, ...]:
    """The functions of the readiness items the installed extensions declared."""
    return tuple(function for _plugin, function in _READINESS_ITEMS.values())


# ───────────────────────────── inbound hooks ─────────────────────────────
#
# A tracker's or a forge's webhook delivers each event to its work item (`routers/webhooks.dispatch`). An
# extension acts on the events of its trade once the work item has them (ADR 0181, round D).
# `hook(session, project, item, event)` (async) returns the outcome `received_events` records, or `None` to
# leave the core's.

#: event type -> (plugin, hook).
_INBOUND_HOOKS: dict[str, tuple[str, Any]] = {}


def declare_inbound_hook(event_type: str, hook: Any, *, plugin: str) -> None:
    """Called by an extension when it loads. Idempotent for the same plugin; another plugin's hook on the
    same event type stops the start."""
    if not callable(hook):
        raise TypeError("an inbound hook is an async callable (session, project, item, event) -> str | None")
    known = _INBOUND_HOOKS.get(event_type)
    if known is not None and known[0] != plugin:
        raise RuntimeError(f"the inbound event `{event_type}` is already hooked by the plugin `{known[0]}`")
    _INBOUND_HOOKS[event_type] = (plugin, hook)


async def run_inbound_hooks(session: Any, project: Any, item: Any, event: Any) -> str | None:
    """The hook an extension declared for the event's type, run; its outcome, or `None`."""
    found = _INBOUND_HOOKS.get(str(event.type))
    if found is None:
        return None
    outcome = await found[1](session, project, item, event)
    return str(outcome) if outcome else None


# ───────────────────────────── destinations of the audit export (ADR 0360) ─────────────────────────────
#
# The deployment ships its audit log to one sink, set in the chart (ADR 0207). An extension that keeps
# destinations of its own declares ONE provider: `await provider(session) -> Sequence[Destination]`
# (`audit_export.destinations`), called every few seconds in a session of the platform's scope. The core
# ships, orders, retries and keeps the cursors; the extension says where to and is told what came of it.

#: What the core's export offers an extension, so that it detects a feature without parsing a version:
#: `destinations` (the provider below, the filter, the cursors' gestures and the retention that waits).
AUDIT_EXPORT_FEATURES: frozenset[str] = frozenset({"destinations"})

_AUDIT_DESTINATIONS: list[Any] = []


def declare_audit_destinations(provider: Any) -> None:
    """Called by an extension when it loads. A second declaration stops the start: two lists of destinations
    could give one cursor to two receivers."""
    if not callable(provider):
        raise TypeError("an audit destinations provider is an async callable (session) -> list[Destination]")
    if _AUDIT_DESTINATIONS and _AUDIT_DESTINATIONS[0] is not provider:
        raise RuntimeError("an audit destinations provider is already declared; only one is allowed")
    if not _AUDIT_DESTINATIONS:
        _AUDIT_DESTINATIONS.append(provider)


def audit_destinations_provider() -> Any | None:
    return _AUDIT_DESTINATIONS[0] if _AUDIT_DESTINATIONS else None


# ───────────────────────────── notices to administrators ─────────────────────────────
#
# An extension declares a kind of personal notice once, with its words, and tells the administrators of an
# organisation or of the platform through `services.administrator_notices` (ADR 0364). The words are fixed
# at declaration: the act passes a reference and a console path, never a text, so no message can carry a
# secret, a host or what a receiver answered.

#: What the core offers an extension that has something to tell, so that it is detected without a version.
NOTICE_FEATURES: frozenset[str] = frozenset({"administrators"})

_KIND_NAME = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
_TITLE_MAX, _LINE_MAX = 120, 300


@dataclass(frozen=True)
class NoticeKind:
    """A kind of notice an extension tells: its stored name, and the title and line every channel carries."""

    name: str
    title: str
    line: str


_NOTICE_KINDS: dict[str, NoticeKind] = {}


def declare_notice_kind(kind: NoticeKind) -> None:
    """Called by an extension when it loads. The same declaration twice is once; a name of the core's, or
    another kind under a declared name, stops the start."""
    from .services.personal_notices import KINDS, SEVERAL

    if not isinstance(kind, NoticeKind):
        raise TypeError(f"a NoticeKind is expected, not {type(kind).__name__}")
    if not _KIND_NAME.match(kind.name) or kind.name in {*KINDS, SEVERAL, "test"}:
        raise ValueError(f"`{kind.name}` cannot name a notice kind of an extension")
    for words, limit in ((kind.title, _TITLE_MAX), (kind.line, _LINE_MAX)):
        if not words.strip() or len(words) > limit or not words.isprintable() or "://" in words:
            raise ValueError(f"notice kind `{kind.name}`: one line of plain words, without a URL")
    if _NOTICE_KINDS.setdefault(kind.name, kind) != kind:
        raise RuntimeError(f"another notice kind is already declared as `{kind.name}`")


def declared_notice_kind(name: str) -> NoticeKind | None:
    """The extension's kind of this name, or `None`."""
    return _NOTICE_KINDS.get(name)


# ───────────────────────────── questions to the people of an app (S112-67, ADR 0396) ──────────────
#
# An extension may ask the customer something, in the customer's own app: the account screen shows what
# `list` answers for this installation and this grant, with two buttons, and the answer goes back to
# `answer`. The core carries both, checks the session, the grant and that the answered question is one
# listed for that grant, writes `app.question.answered` in the audit, and knows nothing of what is asked.


@dataclass(frozen=True, slots=True)
class AppQuestion:
    """One question, in the extension's words. `text`, `title`, `yes` and `no` are plain text, at most 1000,
    120, 60 and 60 characters; `id` is 1 to 100 of `A-Za-z0-9._@+-`, unique among this extension's. A question
    that breaks one of these rules is left out, and the log says so."""

    id: str
    title: str
    text: str
    #: The words of the two buttons.
    yes: str
    no: str
    asked_at: datetime
    #: From then on it is neither shown nor answered.
    expires_at: datetime | None = None


class AppAnswerRefused(Exception):  # noqa: N818 - a decision, not an error
    """Raised by `answer`: a 409 whose `detail` is this sentence, and nothing of the request is kept."""


@dataclass(frozen=True, slots=True)
class AppQuestions:
    """`await list(session, installation, grant)` -> the `AppQuestion`s for this person of this customer;
    `await answer(session, installation, grant, id, choice)` with `choice` `yes` or `no`.

    Both get the request's session, walled to the customer's project; neither commits nor rolls it back.
    `installation` is the `AppInstallation` row, `grant` the person's live `AppGrant`: whether their role may
    see or answer a question is the extension's to say."""

    list: Any
    answer: Any


_APP_QUESTIONS: dict[str, AppQuestions] = {}
_QUESTIONS_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")


def declare_app_questions(name: str, list: Any, answer: Any) -> None:
    """Called by an extension when it loads. `name` prefixes its question ids; two extensions do not declare
    the same one."""
    if not _QUESTIONS_NAME.fullmatch(name):
        raise ValueError(f"a name of questions is 1 to 32 of a-z, 0-9, _ and -, not {name!r}")
    declared = AppQuestions(list, answer)
    if name in _APP_QUESTIONS and _APP_QUESTIONS[name] != declared:
        raise ValueError(f"questions “{name}” already declared")
    _APP_QUESTIONS[name] = declared


def app_questions() -> dict[str, AppQuestions]:
    return dict(_APP_QUESTIONS)
