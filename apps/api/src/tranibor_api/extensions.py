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

import functools
from dataclasses import dataclass, field
from typing import Any

from fastapi import APIRouter
from fastapi.routing import APIRoute, APIWebSocketRoute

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
    _EXPORT_TEMPLATE_PROVIDER.clear()
    _KEPT_ARTIFACT_RETENTION.clear()
    _PROJECT_FIGURES.clear()
    _READINESS_ITEMS.clear()
    _INBOUND_HOOKS.clear()
    reset_gesture_checks()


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
    }
)

#: The identity functions the core serves itself since ADR 0170, so that an extension that used to provide
#: them detects it by announcement, never by version: `approval_freshness` (the organisation's demand for
#: a recent authentication to approve, `GET|PUT /orgs/{org}/security`), `session_revocation` (an
#: administrator ends a member's sessions, `revoke_user_sessions`), `saml` (an identity provider per
#: organisation, `PUT /orgs/{org}/saml` and `/saml/{org}/{login,acs,metadata}`). An extension that serves
#: the same route would stop the start (overlap check): it asks this set first.
IDENTITY_FEATURES: frozenset[str] = frozenset({"approval_freshness", "session_revocation", "saml"})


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


def _uploads(schema: Any) -> list[tuple[str, str]]:
    """The POST paths of a form schema's `format: "asset"` properties (`x-upload`, S42-13)."""
    if not isinstance(schema, dict):
        return []
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return []
    return [
        ("POST", str(prop["x-upload"]))
        for prop in properties.values()
        if isinstance(prop, dict) and prop.get("format") == "asset" and "x-upload" in prop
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
            paths.extend(_uploads(block.get("schema")))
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
    `x-tranibor-access` (or the former `x-choregos-access`, ADR 0226): `read`, `write` or `approval` (a call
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
    "release.approve": "release, environment",
    # Releasing an agent revision to production or to a canary share (S40-02, ADR 0071).
    "agent.release": "agent, channel, version, kind",
    # Sharing a person's artifact, or naming who a workflow publishes one to (S95-17, ADR 0295 §15).
    "artifact.share": "subject_type (user, group, project, org), subject",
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


# ───────────────────────────── the export template provider (S95-17, ADR 0295 §15) ───────────────
#
# An artifact is exported to a presentation or a document in the platform's own plain design, with the
# theme's accent. An extension that holds an organisation's design declares ONE provider:
# `provider(session, org, format) -> bytes | None` (sync or async), where `org` is the organisation's slug and
# `format` is `pptx` or `docx`; None keeps the plain design. What it stores has passed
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


# ───────────────────────────── project figures (ADR 0181, round D) ─────────────────────────────
#
# A project's page carries figures a plugin computes: `Project.has_release_train` and
# `ProjectStats.trains_pending` are the `software-delivery` plugin's (`openapi.yaml` marks them `x-plugin`).
# The core keeps the fields of its contract, at their default, and fills them with what an extension
# declares: `function(session, project)` (sync or async) returns the value. Without the extension the field
# keeps its default. Only a field marked `x-plugin` in the contract may be declared, and one owner each.

#: (component, field) -> (plugin, function). `component` is `Project` or `ProjectStats`.
_PROJECT_FIGURES: dict[tuple[str, str], tuple[str, Any]] = {}
FIGURE_COMPONENTS = ("Project", "ProjectStats")


def declare_project_figure(component: str, field: str, function: Any, *, plugin: str) -> None:
    """Called by an extension when it loads. Idempotent for the same plugin; another plugin's field stops
    the start."""
    if component not in FIGURE_COMPONENTS:
        raise ValueError(f"a project figure goes on {FIGURE_COMPONENTS}, not `{component}`")
    if not callable(function):
        raise TypeError("a project figure is a callable (session, project) -> value")
    if _figure_marks().get((component, field)) != plugin:
        raise ValueError(
            f"`{component}.{field}` is not a field `openapi.yaml` marks `x-plugin: {plugin}`: a plugin fills "
            "only its own fields"
        )
    known = _PROJECT_FIGURES.get((component, field))
    if known is not None and known[0] != plugin:
        raise RuntimeError(f"`{component}.{field}` is already filled by the plugin `{known[0]}`")
    _PROJECT_FIGURES[(component, field)] = (plugin, function)


@functools.cache
def _figure_marks() -> dict[tuple[str, str], str]:
    """(component, field) -> the plugin `openapi.yaml` marks `x-plugin` on it, for `FIGURE_COMPONENTS`. Read
    once per process: the contract does not change while it runs, and parsing it (seconds, in pure Python)
    on every declaration made each `create_app` that loads the extensions take seconds, every API test
    included (main's `python` job went from about an hour to over three)."""
    from tranibor_contracts import load_openapi

    schemas = load_openapi()["components"]["schemas"]
    return {
        (component, name): str(prop["x-plugin"])
        for component in FIGURE_COMPONENTS
        for name, prop in (schemas[component].get("properties") or {}).items()
        if isinstance(prop, dict) and prop.get("x-plugin")
    }


async def project_figures(session: Any, project: Any, component: str) -> dict[str, Any]:
    """field -> value of the figures the installed extensions fill on `component`."""
    import inspect

    found: dict[str, Any] = {}
    for (on, name), (_plugin, function) in _PROJECT_FIGURES.items():
        if on != component:
            continue
        value = function(session, project)
        found[name] = await value if inspect.isawaitable(value) else value
    return found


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
# extension acts on the events of its trade once the work item has them: the `software-delivery` plugin
# boards a merged work item on the release train its workflow takes (ADR 0181, round D).
# `hook(session, project, item, event)` (async) returns the outcome `received_events` records (`boarded`),
# or `None` to leave the core's.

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
