# SPDX-License-Identifier: Apache-2.0
"""The Tranibor FastAPI application."""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from tranibor_adapters import fake_mcp_server, load_extensions
from tranibor_core import telemetry
from tranibor_core.production import (
    is_personal,
    is_production,
    refuse_demo_history_import,
    refuse_demo_inline_worker,
    refuse_demo_mcp_tools,
    refuse_demo_plugin_servers,
    refuse_fakes_in_production,
)
from tranibor_core.subscription_credentials import refuse_in_environment as refuse_subscription_in_environment
from tranibor_core.temporal_connection import refuse_clear_payloads

from . import __version__
from .a2a.push import push_loop
from .adapter_wiring import attach_lexical_memory, attach_outposts
from .audit_export.destinations import destinations_loop
from .audit_export.exporter import Exporter, export_loop
from .audit_retention import Pruner
from .audit_retention import retention_loop as audit_retention_loop
from .bootstrap import bootstrap_installation
from .config import DEFAULT_DOCS_URL, Settings, get_settings
from .content.address import redact as redact_page_addresses
from .content.host import announce as announce_the_content_origin
from .content.host import install_content_host, pages_availability
from .db.session import ALL_ORGS, create_all, dispose_engine, session_scope
from .doors import install_door_guard
from .errors import REQUEST_ID_PATTERN, install_error_handlers, internal_error
from .events import PostgresRelay
from .framing import never_framed
from .internal_api_guard import announce as announce_the_internal_api_guard
from .internal_api_guard import install_internal_api_guard
from .knowledge import offload
from .knowledge.conversion import conversions
from .knowledge.originals_move import sweep_loop
from .logging import bind, clear, configure_logging, get_logger
from .mcp.product_docs import product_docs_loop
from .metrics import expose, http_requests, refresh_loop
from .origin_guard import check_cors_origins, install_origin_guard
from .outposts import rendezvous as outpost_rendezvous
from .owner_sign_in import check_the_owner_key
from .personal_installation import check_the_installation, refuse_what_the_settings_forbid
from .personal_seed import seed_personal_starter
from .routers import (
    actions,
    activity,
    admin,
    adoption,
    agent_imports,
    agent_realtime,
    agent_releases,
    agent_session_pods,
    agent_sessions,
    agent_social,
    agents,
    apps,
    artifact_records,
    ask_skills,
    ask_sources,
    assistant_catalogue,
    assistant_conversations,
    assistant_data,
    assistant_embed,
    assistant_knowledge,
    assistant_memory,
    assistant_tasks,
    assistants,
    auth,
    automation_grants,
    budget_alerts,
    chat_events,
    connected_accounts,
    connector_catalogue,
    connectors,
    conversation_actions,
    conversation_candidates,
    conversation_files,
    conversation_interfaces,
    conversation_jobs,
    conversations,
    costs,
    data_policy,
    delegations,
    demo_history,
    device_sign_in,
    egress,
    embed_token,
    event_proposals,
    event_rules,
    findings,
    github_app,
    integrations,
    internal,
    knowledge,
    lent_subscriptions,
    linked_accounts,
    machine_accounts,
    mcp_admin_routes,  # noqa: F401 - registers the routes the MCP door's administration tools call
    mcp_catalogue,
    mcp_gateway,
    mcp_requests,
    me_ask,
    me_code_sessions,
    me_runners,
    member_profiles,
    member_secrets,
    memories,
    memory,
    mentionables,
    model_catalogue,
    model_providers,
    models,
    my_sessions,
    my_space,
    my_work,
    notice_channels,
    notice_rules,
    org_automations,
    org_code_sessions,
    org_connectors,
    org_groups,
    org_security,
    outbound_proxy,
    outposts,
    passkeys,
    pending,
    permissions,
    person_artifacts,
    platform_data_retention,
    platform_identity,
    platform_users,
    plugin_sources,
    plugins,
    procedures,
    projects,
    push_subscriptions,
    readiness,
    received_events,
    remote_credentials,
    runs,
    saml,
    scoped_skills,
    search,
    skill_catalogue,
    skills,
    space_policy,
    templates,
    theme,
    tool_offers,
    triggers,
    ui,
    usage,
    webhooks,
    work_item_handoff,
    work_item_responsibility,
    workflow_catalogue,
    workflows,
    workitems,
    write_batches,
)
from .security import check_session_secret
from .services import artifact_pages, turn_drain
from .services import chat_socket as chat_socket_service
from .services.action_relay import relay_loop
from .services.apps.passes import apps_loop
from .services.assistant_retention import retention_loop
from .services.assistant_tasks import task_loop
from .services.connector_discovery import discovery_loop
from .services.conversation_gate import set_conversation_source
from .services.data_retention import DataPruner, data_retention_loop
from .services.egress_calls import write_calls_forever
from .services.installed_suites import installed_suite_source, wrapped_by_suites
from .services.mcp_catalogue_feed import feed_loop as mcp_catalogue_feed_loop
from .services.memory_access import warn_of_shared_tenants
from .services.plugin_defaults import check_configuration, reconcile_in_background
from .services.plugin_supply import index_refresh_loop, warm_shipping
from .services.private_egress import refuse_unbound_ranges
from .services.run_audit import run_audit_loop
from .services.skill_scanner import mirror_loop
from .services.temporal_keys import install_organisation_data_keys
from .services.usage_months import usage_loop
from .services.web_push import enabled as web_push_enabled
from .services.web_push import web_push_loop
from .subscription_ingress import install_subscription_ingress

API_PREFIX = "/api/v1"
logger = get_logger("choregos.api")


def _audit_exporter(settings: Settings) -> Exporter | None:
    if not settings.audit_export:
        return None
    if settings.is_sqlite:
        logger.warning("audit.export.sqlite", detail="SQLite keeps no audit chain: nothing to export")
        return None
    return Exporter.from_settings(settings)


def _ships_to_destinations(settings: Settings) -> bool:
    from .extensions import audit_destinations_provider

    return audit_destinations_provider() is not None and not settings.is_sqlite


def _audit_pruner(settings: Settings) -> Pruner | None:
    if settings.audit_retention_days <= 0:
        return None
    if settings.is_sqlite:
        logger.warning("audit.retention.sqlite", detail="SQLite keeps no audit chain: nothing to prune")
        return None
    return Pruner.from_settings(settings)


def _housekeeping(settings: Settings) -> list[Coroutine[Any, Any, None]]:
    """The loops of ADR 0358: what each ended run did, into the audit log, always on; data retention and
    journal compaction off by default, and on, a rule below its floor stops the API."""
    loops = [run_audit_loop(settings.run_summary_interval_s)]
    pruner = DataPruner.from_settings(settings)
    if pruner.active:
        loops.append(data_retention_loop(settings, pruner))
    return loops


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:  # noqa: PLR0915 - the start and the stop
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    telemetry.configure_tracing("choregos-api")
    logger.info("API starting", env=settings.env, fakes=settings.fakes)
    # The fakes are a bench's switch: in staging and prod, the API does not start on them (S80-03).
    refuse_fakes_in_production(environment=settings.env, fakes=settings.fakes, process="API")
    # One person's own installation (ADR 0242): SQLite and two bootstrap addresses are refused there.
    refuse_what_the_settings_forbid(settings)
    # A person's model subscription is never a platform process's (ADR 0264).
    refuse_subscription_in_environment("API")
    # Temporal's histories are encrypted in staging and prod, or the operator said otherwise (ADR 0220).
    if not settings.fakes:
        refuse_clear_payloads(environment=settings.env)
        # An organisation's payloads under its own data key, wrapped by the key wrapper (ADR 0225).
        install_organisation_data_keys()
    # An opt-in that never activates implicitly, and only on a development machine under the fakes (ADR 0212).
    if settings.demo_inline_worker:
        refuse_demo_inline_worker(environment=settings.env, fakes=settings.fakes)
    # The demonstration history import (ADR 0216): never on in staging or prod.
    refuse_demo_history_import(environment=settings.env, enabled=settings.demo_history_import)
    # The demonstration MCP server (ADR 0213): refused elsewhere; its file is read now.
    if settings.demo_mcp_tools:
        refuse_demo_mcp_tools(environment=settings.env, fakes=settings.fakes)
        fake_mcp_server()
    # Plugin servers run in-process (ADR 0218): refused elsewhere; its file is read now.
    if settings.demo_plugin_servers:
        refuse_demo_plugin_servers(environment=settings.env, fakes=settings.fakes)
        from .services.plugin_servers import in_process_servers

        in_process_servers(settings)
    # Private ranges plugin servers may reach (ADR 0224 §6a): on a multi-organisation deployment each is
    # owned by one organisation, or the API does not start.
    refuse_unbound_ranges(settings)
    if not settings.is_sqlite:
        await _refuse_the_superuser()
    else:
        # SQLite only: a file or memory database, thrown away with the process, that no migration
        # follows. Everywhere else the schema comes from Alembic, `dev` included. The opposite
        # created the tables when the API started, and the next migration ran into
        # `relation "agent_backends" already exists`: the deployment failed blaming the
        # migrations, when it was the API that had taken their place.
        await create_all()
    # The posture recorded at the first start, and what it refuses (ADR 0242): before anything starts or
    # writes, the bootstrap's memberships included, which the recorded posture governs.
    await check_the_installation(settings)
    # Two projects with one memory tenant (S112-03): said at each start, since nothing can separate them.
    async with session_scope(orgs=ALL_ORGS) as session:
        await warn_of_shared_tenants(session)
    _warn_without_secrets_key(settings.fakes)
    # What the run's API guard does here, and what to configure when it cannot refuse (ADR 0144).
    announce_the_internal_api_guard(settings)
    announce_the_content_origin(settings)
    _warn_without_egress_report_key(settings)
    metrics_refresh = asyncio.create_task(
        refresh_loop(settings.metrics_refresh_seconds, settings.metrics_history_refresh_seconds)
    )
    relay = None if settings.is_sqlite else PostgresRelay(settings.database_url)
    if relay is not None:
        if settings.outposts:
            # The outposts' wake-ups travel on a second channel of the same connection (ADR 0148 §7):
            # they are not platform events, and carry an id and nothing else.
            relay.listen_also(outpost_rendezvous.CHANNEL, outpost_rendezvous.woken)
        relay.start()
    await bootstrap_installation(settings)
    # A personal installation's starter, in its owner's personal space, once that person exists (ADR 0242 §8):
    # recorded once, and it never stops the API.
    if is_personal(settings.env):
        await seed_personal_starter(settings)
    # Conversions a stopped replica left behind (ADR 0051): pending ones, and stale `converting`.
    await conversions.recover()
    # The orchestrator's workers in this process, once the schema exists (ADR 0212): opt-in, fakes, dev.
    inline_worker = None
    if settings.demo_inline_worker:
        from .demo_inline import start_inline_worker

        inline_worker = await start_inline_worker(settings)
    # Approved actions whose start after the commit was lost (ADR 0085), once the schema exists.
    action_relay = asyncio.create_task(relay_loop())
    # A2A push notifications (ADR 0078 §5): read from the persisted events, at least once.
    a2a_push = asyncio.create_task(push_loop())
    # Assistant tasks (ADR 0137): each subscriber's schedules and polls, then the delivery of their outputs.
    assistant_task_loop = asyncio.create_task(task_loop())
    # Web Push (ADR 0194 §3): what waits for a person, told to their devices; off without a VAPID key.
    web_push_task = asyncio.create_task(web_push_loop(settings)) if web_push_enabled(settings) else None
    # The deployment's default plugins in every organisation (ADR 0093 §5), once the schema and the
    # bootstrap organisation exist. In the background: a slow source never holds the readiness probe.
    plugin_defaults = asyncio.create_task(reconcile_in_background(settings))
    # The skill scanner's local OSV mirror (ADR 0095), rebuilt in each replica.
    osv_mirror = asyncio.create_task(mirror_loop(settings))
    # The plugin sources' index, read once now: the first listing of the library does not wait for it.
    shipping_warmup = asyncio.create_task(warm_shipping(settings))
    # Each remote plugin source's index, read now and every ten minutes: a new version shows on an
    # organisation's plugin list without anybody waiting for a source or opening the page first.
    plugin_index_refresh = asyncio.create_task(index_refresh_loop(settings))
    # The MCP catalogue's signed feed (ADR 0263): off unless the deployment names it; each replica
    # serves what it kept, then downloads at start and about daily.
    mcp_catalogue_feed = asyncio.create_task(mcp_catalogue_feed_loop(settings))
    # Each MCP connector discovered again once its organisation's interval has passed (ADR 0254 §4): a drift
    # of a tool's definition closes its operation and is told without a person running a discovery.
    connector_discovery = asyncio.create_task(discovery_loop(settings))
    # The daily purge of assistants' conversations and memories past their retention (S63-16).
    assistant_retention = asyncio.create_task(retention_loop(settings.assistant_retention_interval_s))
    # The SIEM export of the audit chains (S80-05b, ADR 0207). Off by default; on, a setting that cannot
    # build the sink stops the API here, since a log that was meant to leave and does not is worse than a
    # refusal. PostgreSQL only: SQLite keeps no chain.
    audit_exporter = _audit_exporter(settings)
    audit_export = asyncio.create_task(export_loop(settings, audit_exporter)) if audit_exporter else None
    # The audit log's retention (ADR 0221). Off by default; on, a rule that cannot be applied (too short, an
    # organisation's shorter than the deployment's) stops the API here.
    audit_pruner = _audit_pruner(settings)
    audit_retention = (
        asyncio.create_task(audit_retention_loop(settings, audit_pruner)) if audit_pruner else None
    )
    # Slack's Socket Mode (ADR 0273 §6): one connection per chat connector in mode `socket`; no task when off.
    chat_socket = chat_socket_service.start(settings)
    # When each opened host was last called (ADR 0066); the months of usage, opened, closed after their end,
    # and their named rows purged (ADR 0383); and the calls through an outpost that ran out of time where
    # nobody polls or calls any more (ADR 0149 §5); and the documentation of the other products (ADR 0150).
    background = [
        asyncio.create_task(loop)
        for loop in (
            write_calls_forever(),
            *([outpost_rendezvous.sweep_loop()] if settings.outposts else []),
            sweep_loop(settings.knowledge_originals_sweep_interval_s),
            # The audit's destinations an extension keeps (ADR 0360), beside the deployment's own sink.
            *([destinations_loop(settings)] if _ships_to_destinations(settings) else []),
            *_housekeeping(settings),
            usage_loop(settings.usage_interval_s),
            product_docs_loop(settings),
            # What apps leave to a pass of every minute (S112-12): one replica at a time does it.
            apps_loop(settings),
        )
    ]
    yield
    await turn_drain.drain_at_exit(settings.turn_drain_s)  # before anything a turn uses is closed
    if settings.demo_plugin_servers:
        from .services.plugin_servers import stop_in_process_servers

        await stop_in_process_servers()
    if inline_worker is not None:
        from .demo_inline import stop_inline_worker

        await stop_inline_worker(inline_worker)
    # A conversion cut here stays `converting`; the next start-up takes it back once stale.
    await conversions.stop()
    # The external knowledge indexes' adapters (ADR 0291): their connections end with the API.
    from .knowledge.backends.connectors import close_adapters

    await close_adapters()
    if relay is not None:
        await relay.stop()
    for task in (
        metrics_refresh,
        action_relay,
        a2a_push,
        plugin_defaults,
        osv_mirror,
        shipping_warmup,
        plugin_index_refresh,
        mcp_catalogue_feed,
        connector_discovery,
        assistant_retention,
        assistant_task_loop,
        *([web_push_task] if web_push_task else []),
        *([audit_export] if audit_export else []),
        *([audit_retention] if audit_retention else []),
        plugin_defaults,
        osv_mirror,
        shipping_warmup,
        *background,
        *([chat_socket] if chat_socket else []),
    ):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    offload.shutdown()  # the knowledge worker: its child is killed, nothing waits for it
    await dispose_engine()
    telemetry.shutdown_tracing()
    logger.info("API stopping")


def _warn_without_secrets_key(fakes: bool) -> None:
    """Connector secrets typed in the console need a key from the deployment (ADR 0058). Without
    one the API still runs — references (`env:`) keep working — but a write of a value answers 409:
    say it once, at start-up, rather than at the first administrator who tries."""
    from .secret_store import ENV_KEKS, keyring_from_env

    if fakes:
        return
    if keyring_from_env() is None:
        logger.warning(
            "secrets.key_missing", detail=f"{ENV_KEKS} is not set: connector secrets cannot be typed"
        )


def _warn_without_egress_report_key(settings: Any) -> None:
    """Without the proxy's key, an agent can post its own run's network counters (ADR 0145). The
    API still runs, as before the key existed: say it once, at start-up."""
    if settings.fakes or settings.egress_report_key:
        return
    logger.warning(
        "egress.report_key_missing",
        detail="TRANIBOR_EGRESS_REPORT_KEY is not set: an agent can rewrite its run's network counters",
    )


async def _refuse_the_superuser() -> None:
    """A PostgreSQL superuser ignores RLS: with it, the isolation of the organisations does not
    exist, whatever the policies say. We say so at startup, loudly, and we refuse outside
    development, because a multi-tenant platform without isolation lies."""
    from sqlalchemy import text

    from .db.session import get_engine

    async with get_engine().connect() as conn:
        superuser = (
            await conn.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user"))
        ).scalar()
    if superuser:
        message = (
            "the API connects to PostgreSQL as a SUPERUSER: RLS does not apply, "
            "the organisations are not isolated. Use an application role without SUPERUSER."
        )
        if is_production(get_settings().env):
            raise RuntimeError(message)
        logger.error(message)


def _check_the_edition(settings: Any) -> None:
    """What the deployment announces must be what is loaded (ADR 0024).

    The edition that runs is not a chart value: it is the enterprise extension that declares it
    when it loads. Nothing linked the two. An operator who writes `global.edition: enterprise` on
    community images thus got a platform that starts, looks healthy, and refuses the second
    organisation, the symptom arriving weeks after the cause, on an action with no apparent
    relation.

    The refusal is at startup and it names what is missing. The reverse is not refused: a
    deployment that announces nothing and loads the enterprise extension is simply a deployment
    that forgot to say so, and denying it startup would help nobody; the `tranibor_edition_info`
    metric and `GET /edition` tell the truth in both cases.
    """
    from .edition import ENTERPRISE, current

    if settings.edition == ENTERPRISE and current() != ENTERPRISE:
        raise RuntimeError(
            "global.edition=enterprise but no enterprise edition extension declared itself. "
            "The image is the community edition's, or the `choregos-ee` package is not "
            "installed, or its `tranibor.plugins` entry point does not call `declare`. "
            "Fix the image, or set global.edition=community again."
        )


def _include_extension_routers(app: FastAPI, core_routers: tuple[APIRouter, ...]) -> set[tuple[str, str]]:
    """The routers declared by the extensions (`extensions.declare_router`), AFTER those of the core.

    An overlap with a route of the core stops the startup: Starlette would serve one and ignore the
    other without a word (see `extensions.py`).

    What the core serves is read from ITS routers, not from `app.routes`: since FastAPI 0.141, an
    included router appears there as an opaque `_IncludedRouter`, and the first version of this
    guard, which walked `app.routes`, saw no overlap.
    """
    from .extensions import declared_routers, signatures

    served: set[tuple[str, str]] = set()
    for core_router in core_routers:
        served |= signatures(core_router, API_PREFIX)
    for router in declared_routers():
        overlapping = signatures(router, API_PREFIX) & served
        if overlapping:
            listed = ", ".join(f"{m} {p}" for m, p in sorted(overlapping))
            # A test matches these words, and the message stays French with them.
            raise RuntimeError(
                f"un greffon déclare des routes déjà servies : {listed}. "  # lang: fr-ok
                "Un greffon AJOUTE des routes ; "  # lang: fr-ok
                "remplacer celles du cœur se demande par une couture nommée."  # lang: fr-ok
            )
        app.include_router(router, prefix=API_PREFIX)
        served |= signatures(router, API_PREFIX)
    return served


def _check_the_sections(served: set[tuple[str, str]]) -> None:
    """The administration sections of the extensions (ADR 0032): an invalid manifest, an unknown
    permission, or a path that no route serves stops the startup: a section that leads nowhere is
    a broken screen, discovered by an administrator at the worst moment.

    The refusal messages stay French: the tests of the sections match them.
    """
    import re

    import tranibor_contracts as contracts
    from jsonschema import Draft202012Validator

    from .extensions import declared_sections, section_paths
    from .rbac import Permission
    from .routers.ui import choice_permissions

    def shape(path: str) -> str:
        return re.sub(r"\{[^}]*\}", "{}", path)

    validator = Draft202012Validator(contracts.load_schema("ui-manifest.schema.json"))
    known = {(method, shape(path)) for method, path in served}
    for section in declared_sections():
        name = section.get("id", "?")
        errors = sorted(validator.iter_errors(section), key=lambda e: list(e.path))
        if errors:
            detail = "; ".join(f"{'.'.join(str(p) for p in e.path) or '(root)'}: {e.message}" for e in errors)
            raise RuntimeError(f"section d'administration `{name}` invalide : {detail}")  # lang: fr-ok
        known_permissions = {p.value for p in Permission}
        if section["permission"] not in known_permissions:
            raise RuntimeError(
                f"section `{name}` : permission inconnue `{section['permission']}`"  # lang: fr-ok
            )
        for block in section["blocks"]:
            if "permission" in block and block["permission"] not in known_permissions:
                raise RuntimeError(f"section `{name}` : unknown block permission `{block['permission']}`")
        unknown = sorted(choice_permissions(section["blocks"]) - known_permissions)
        if unknown:
            raise RuntimeError(f"section `{name}` : unknown choice permission `{unknown[0]}`")
        forms = [b for b in section["blocks"] if b["kind"] == "form"]
        for block in forms:
            fields = set(block.get("schema", {}).get("properties", {}))
            for fact in block.get("facts", []):
                if fact["key"] in fields:
                    raise RuntimeError(
                        f"section `{name}` : fact `{fact['key']}` is also a field of form `{block['title']}`"
                    )
            for excluded in block.get("excludes", []):
                if not any(other is not block and other["title"] == excluded for other in forms):
                    raise RuntimeError(
                        f"section `{name}` : form `{block['title']}` excludes `{excluded}`, "
                        "which names no other form block"
                    )
        for method, path in section_paths(section):
            if (method, shape(API_PREFIX + path)) not in known:
                raise RuntimeError(
                    f"section `{name}` : `{method} {path}` n'est servi par aucune route"  # lang: fr-ok
                )


def _mount_the_outposts_door(app: FastAPI, settings: Any) -> None:
    """The outposts' door (ADR 0148), the third: at the root and out of the OpenAPI document like the
    two others, and mounted only when `TRANIBOR_OUTPOSTS` is on. Off, an outpost's daemon meets a 404
    that is none of its contract's problems: the switch stops every outpost at once (ADR 0147 §12).
    On, a door without its public origin or its signing key stops the start-up, naming the setting."""
    if not settings.outposts:
        return
    from .outposts import check_the_door
    from .outposts import router as outposts_door

    check_the_door(settings)
    app.include_router(outposts_door)


def _check_the_settings(settings: Settings) -> None:
    """What stops the API before it builds anything, naming the setting at fault."""
    # The API signs the sessions, so it alone refuses a session secret that cannot sign safely: the
    # orchestrator and the migrations Job build the same Settings without it (see `check_session_secret`).
    check_session_secret(settings)
    # A personal installation's owner key (ADR 0242 §4): a key file that is set and unreadable stops it here.
    check_the_owner_key(settings)
    # The plugin sources and default plugins (ADR 0093): an unreadable configuration stops the API here,
    # naming the setting, rather than answering 500 at the first install.
    check_configuration(settings)


def create_app() -> FastAPI:
    settings = get_settings()
    attach_lexical_memory()
    attach_outposts()
    # The extensions installed alongside (enterprise edition, house connectors) register
    # themselves. A declared extension that does not load stops the startup, on purpose.
    load_extensions()
    _check_the_edition(settings)
    _check_the_settings(settings)
    # The conversation suites of the assistants an organisation installed count at the promotion gate
    # (S63-17): played by the `SuitePlayer` a deployment (or a test) registers, none without one.
    set_conversation_source(installed_suite_source, wraps=wrapped_by_suites)
    app = FastAPI(
        title="Tranibor API",
        # The package's version, not a constant: the API announced itself as `1.0.0` from the first
        # day, and the dev tenant's `/openapi.json` repeated it while the chart and the packages
        # were at 0.4.1. A version that lies is what this repository hunts.
        version=__version__,
        description="A work item comes in, a controlled production release comes out.",
        lifespan=lifespan,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    check_cors_origins(settings)
    # The run's API answers only where runs are (ADR 0144): one guard for everything under
    # `/api/v1/internal`. Added first, so innermost: its 404 goes back through the same middlewares as
    # the router's own for an unknown path, and is logged with its request id.
    install_internal_api_guard(app)
    # A body that carries a model subscription credential never reaches a route of the run's API
    # (ADR 0264). After the guard, so outside it: a refused body is never read by anything else.
    install_subscription_ingress(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        # Every request header apps/web/src/lib/api.ts sets (Content-Type, and X-File-Name on a section's
        # upload, S95-21), plus the credentials and tracing ones; never `*`.
        allow_headers=["Authorization", "Content-Type", "Accept", "X-Request-Id", "X-File-Name"],
        expose_headers=["X-Request-Id"],
    )
    install_error_handlers(app)
    from .org_alias_middleware import OrgAliasMiddleware

    # A former slug is replaced before anything routes (ADR 0090); the log keeps the path as it was sent.
    app.add_middleware(OrgAliasMiddleware)
    from .rate_limit import install as install_the_rate_limiter

    install_the_rate_limiter(app, settings.rate_limit_per_minute, settings.download_rate_limit_per_minute)
    # After the limiter and before the logging middleware: logging stays outermost, so a refusal is
    # logged with its request id.
    install_origin_guard(app)
    # A personal installation answers through its edge only, which names the door (ADR 0242 §6): outside the
    # origin guard and the limiter, inside the logging middleware, so that a refusal is logged with its id.
    install_door_guard(app)

    @app.middleware("http")
    async def logging_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        start = time.perf_counter()
        clear()
        # One identifier per request, taken from the input if there is one (ingress, client),
        # returned in the response: it is what links an API log to a front-end log.
        supplied = request.headers.get("x-request-id", "")
        request_id = supplied if REQUEST_ID_PATTERN.fullmatch(supplied) else uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        bind(path=request.url.path, method=request.method, request_id=request_id)
        try:
            response = await call_next(request)
        except Exception:
            # Logged here, with the request id; answered as problem+json carrying the same id
            # (S26-02) — Starlette answered a plain-text "Internal Server Error".
            logger.exception("unhandled error", path=request.url.path)
            response = internal_error(request, request_id)
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers.update({"X-Response-Time-Ms": str(duration_ms), "X-Request-Id": request_id})
        never_framed(response.headers)
        route = getattr(request.scope.get("route"), "path", redact_page_addresses(request.url.path))
        http_requests.labels(request.method, route, str(response.status_code)).inc()
        if not request.url.path.startswith(("/healthz", "/readyz")):
            logger.info("request", status=response.status_code, duration_ms=duration_ms)
        return response

    # The content host (ADR 0301): outermost, so that a request for it meets no session, no CORS, no route of
    # the API and no log of its path. Nothing is added to the middlewares after it.
    install_content_host(app, artifact_pages.resolve, artifact_pages.theme_font)

    core_routers = (
        auth.router,
        device_sign_in.router,
        passkeys.router,
        my_sessions.router,
        push_subscriptions.router,
        org_security.router,
        usage.router,
        space_policy.router,
        saml.router,
        ui.router,
        search.router,
        mentionables.router,
        theme.router,
        integrations.router,
        procedures.router,
        platform_identity.router,
        platform_users.router,
        platform_data_retention.router,
        projects.router,
        readiness.router,
        connectors.router,
        model_providers.router,
        org_connectors.router,
        ask_sources.router,
        automation_grants.router,
        org_automations.router,
        me_code_sessions.router,
        org_code_sessions.router,
        tool_offers.router,
        mcp_catalogue.router,
        connector_catalogue.router,
        remote_credentials.router,
        github_app.router,
        actions.router,
        workflows.router,
        workflow_catalogue.router,
        models.router,
        model_catalogue.router,
        data_policy.router,
        workitems.router,
        work_item_handoff.router,
        work_item_responsibility.router,
        my_work.router,
        runs.router,
        activity.router,
        findings.router,
        memory.router,
        memories.router,
        adoption.router,
        costs.router,
        budget_alerts.router,
        demo_history.router,
        egress.router,
        permissions.router,
        outbound_proxy.router,
        mcp_gateway.router,
        mcp_requests.router,
        outposts.router,
        me_runners.router,
        templates.router,
        admin.router,
        org_groups.router,
        linked_accounts.router,
        linked_accounts.me_router,
        member_profiles.router,
        member_profiles.me_router,
        agents.router,
        agent_social.router,
        agent_releases.router,
        agent_sessions.router,
        conversations.router,
        conversation_actions.router,
        conversation_interfaces.router,
        conversation_files.router,
        person_artifacts.router,
        write_batches.router,
        artifact_records.router,
        conversation_jobs.router,
        me_ask.router,
        pending.router,
        assistant_conversations.router,
        embed_token.router,
        conversation_candidates.router,
        assistant_catalogue.router,
        assistant_tasks.router,
        chat_events.router,
        event_proposals.router,
        event_rules.router,
        my_space.router,
        notice_channels.router,
        notice_rules.router,
        delegations.router,
        agent_imports.router,
        agent_realtime.router,
        agent_session_pods.router,
        skills.router,
        ask_skills.router,
        skill_catalogue.router,
        scoped_skills.router,
        assistants.router,
        assistant_memory.router,
        assistant_knowledge.router,
        assistant_data.router,
        assistant_embed.router,
        connected_accounts.router,
        member_secrets.router,
        lent_subscriptions.router,
        plugins.router,
        plugin_sources.router,
        knowledge.router,
        webhooks.router,
        received_events.router,
        machine_accounts.router,
        triggers.router,
        *apps.routers,
        internal.router,
    )
    for router in core_routers:
        app.include_router(router, prefix=API_PREFIX)
    _check_the_sections(_include_extension_routers(app, core_routers))

    # The MCP door for external clients (ADR 0030): at the root, as R-SOC-MCP-01 requires, outside
    # the OpenAPI schema: MCP is its own protocol, and its tools are tested where they are defined.
    from .mcp import router as mcp_door

    app.include_router(mcp_door)
    # The A2A door (ADR 0078), beside it and out of the OpenAPI document for the same reason.
    from .a2a import router as a2a_door

    app.include_router(a2a_door)
    _mount_the_outposts_door(app, settings)
    # The CLI, served by the instance it talks to (S62-08): at the root, where the install scripts
    # and `tranibor self update` fetch it through the console's host; outside the OpenAPI schema.
    from .routers import downloads

    app.include_router(downloads.router)

    @app.get("/metrics", tags=["session"], operation_id="metrics", include_in_schema=False)
    async def metrics() -> Response:
        """The series that the dashboards and the alerts read (see `metrics.py`)."""
        return Response(content=expose(), media_type="text/plain; version=0.0.4; charset=utf-8")

    @app.get("/healthz", tags=["session"], operation_id="healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    def _build_revision() -> str | None:
        """The source revision the image was built from (`TRANIBOR_BUILD_REVISION`, set by the build).

        Public like the rest of `/edition`. Anything that is not a hex commit id is dropped, so a
        misconfigured variable cannot put free text in a public response.
        """
        value = os.environ.get("TRANIBOR_BUILD_REVISION", "").strip()
        return value if re.fullmatch(r"[0-9a-f]{7,40}", value) else None

    def _docs_url() -> str:
        """Where the console's help links point (`TRANIBOR_DOCS_URL`, S62-11), without a trailing slash.

        Only an `http(s)` address is served: the console puts it in an `href`, and a `javascript:`
        value set by mistake must not become a link. Anything else gives the public site.
        """
        value = get_settings().docs_url.strip().rstrip("/")
        return value if re.fullmatch(r"https?://[^\s\"'<>]+", value) else DEFAULT_DOCS_URL

    async def running_edition() -> dict[str, Any]:
        """Which edition runs, and what it allows itself (ADR 0024).

        Without a route, the only way to know what one is connected to would be to attempt an action
        and read the refusal. An operator must be able to ask.
        """
        from .edition import CORE_LICENCE, current, edition_licence, edition_version, features, publisher

        return {
            "docs_url": _docs_url(),
            "edition": current(),
            "features": sorted(features()),
            "version": __version__,
            "publisher": publisher(),
            "edition_version": edition_version(),
            "licence": CORE_LICENCE,
            "edition_licence": edition_licence(),
            "build": {"revision": _build_revision()},
            "pages": pages_availability(get_settings()),
        }

    # The contract places it under `/api/v1` (`servers: /api/v1`): that is where the console asks
    # for it, since Next relays only that prefix. It used to be served only at the root, which the
    # Ingress sends to the console: nobody outside the cluster could read it. The root stays
    # served, outside the schema, for the probes and the operating docs that cite it.
    app.add_api_route(
        f"{API_PREFIX}/edition", running_edition, methods=["GET"], tags=["session"], operation_id="edition"
    )
    app.add_api_route("/edition", running_edition, methods=["GET"], include_in_schema=False)

    @app.get("/readyz", tags=["session"], operation_id="readyz")
    async def readyz() -> Any:
        """Ready = the database AND Temporal answer. Otherwise 503: the pod takes no traffic.

        Temporal was not checked: a pod whose Temporal was unreachable stayed in the service and
        answered 500 on every decision and every webhook.
        """
        from sqlalchemy import text

        from .db.session import get_engine
        from .temporal import RealTemporal, get_temporal

        turn_drain.refuse_if_draining()  # a pod about to stop takes no traffic
        try:
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception as exc:
            return JSONResponse(
                {"status": "not_ready", "detail": f"database: {str(exc)[:200]}"}, status_code=503
            )
        temporal = get_temporal()
        if isinstance(temporal, RealTemporal):
            try:
                client = await asyncio.wait_for(temporal.client(), timeout=2.0)
                if not await asyncio.wait_for(client.service_client.check_health(), timeout=2.0):
                    raise RuntimeError("check_health answered no")
            except Exception as exc:
                return JSONResponse(
                    {"status": "not_ready", "detail": f"temporal: {str(exc)[:200]}"}, status_code=503
                )
        return {"status": "ready"}

    return app


app = create_app()


def main() -> None:
    """Entry point `choregos-api`."""
    import uvicorn

    settings = get_settings()
    if settings.internal_port:
        # Two listeners (ADR 0319): no reload, one process.
        from .serve import main as serve

        serve()
        return
    uvicorn.run(
        "tranibor_api.main:app",
        host="0.0.0.0",  # noqa: S104 - container
        port=settings.port,
        reload=settings.env == "dev",
        log_config=None,
        timeout_keep_alive=settings.http_keep_alive_s,
    )
