# SPDX-License-Identifier: Apache-2.0
"""`web_search`: the governed way an agent finds pages on the web (S40-01g, ADR 0083).

A search query is outbound text written by an agent that has read the work item, the repository and the
memories. What matters is what the search provider does with it. So this built-in tool:

- is offered only when the organisation's ceiling opens it, the project's policy does not close it, the
  organisation has a `web_search` connector turned on for the project, and that backend's declared data
  handling (retention, reuse, region; ADR 0083 §3) meets both — `tranibor_core.web_search.shortfalls`.
  A member's space has no policy anyone edits: whether an engine that may reuse queries serves it is the
  organisation's space policy's to say (`judged_under`, ADR 0386), under the same ceiling;
- refuses a query that redaction would change (422 `query_redacted`): nothing is rewritten, nothing is
  sent;
- calls the backend from the API, its key resolved here, under the organisation's network ceiling and
  egress allowlist; the organisation's queries to one backend are counted per minute (429);
- returns links and snippets, never pages, each saying whether the run's network lets `web_fetch` read
  it (`fetchable`).

Several connectors may serve a project (ADR 0386). They are asked in the order the organisation gives
(`priority`, then the name): when one cannot answer, the next one is, under the same rules, each already
within the ceiling's and the policy's bounds. **One question reaches two engines at most**: each engine
asked is one more third party that read it. An engine that failed is asked last for a minute, so that a
provider's outage costs its timeout once a minute, not at every search. What was tried is in the event.

The router writes the ledger row (`search:<backend>`) and the event, which carries the query's
fingerprint and length, never its text (ADR 0015). **Every engine the question was sent to has a ledger
line**, whether it answered or not (ADR 0386, amended): its `requests_per_minute` counts the questions
that left, and the spending shows them. The engine that answered, or whose refusal is returned, has the
call's own line (`Backend.asked` says whether it was reached); each other one asked has a line at zero
(`lines_of_the_others_asked`). An engine refused before it was asked has none: nothing was sent. That
is the network bound and the connector's rate (`_refused_before_asking`), and what `_ask` finds before
the question leaves: a key that cannot be read, a declaration the adapter refuses to build, an outbound
proxy that cannot be used. Such an engine rests like one that failed, takes none of the two places and
is never the engine a refusal is booked to while another one was really asked.

A connector the live eval matrix declared on a case's fake web (`fake_scene: web`, #1378) is served by that
scene, where the deployment serves eval fakes (`TRANIBOR_EVAL_FAKE_SCENES`): its results are the case's,
and `eval_web_scene` is what `web_fetch` reads the case's pages from for the projects it is turned on for.
The API refuses `fake_scene` on every declaration and edit; nothing else changes — the ceiling, the
policy, the data handling, the guard and the ledger hold as for any backend.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.policy import WebSearchPolicy
from tranibor_core import utcnow
from tranibor_core.network import allowed
from tranibor_core.outbound_proxy import OutboundProxyError
from tranibor_core.redaction import redact
from tranibor_core.web_search import DataHandling, declared_engine, shortfalls, stricter

from ..db.models import CostLedger, Organization, OrgConnector, Project
from ..db.session import outside_the_transaction
from ..logging import get_logger
from . import space_policy
from .catalogue_rights import connector_enabled_for
from .definitions import ceiling_of, effective_policy, policy_model
from .outbound_proxy import proxy_scope
from .platform_network import ceiling_network, decide, journal
from .spaces import is_space
from .web_caller import WebCaller

if TYPE_CHECKING:
    from tranibor_adapters.fakes.scenes import WebScene

logger = get_logger("tranibor.web_search")

TOOL_NAME = "web_search"
MAX_RESULTS = 10
MAX_QUERY_CHARS = 400
#: How many engines one question may be sent to.
MAX_ENGINES_ASKED = 2
#: How long an engine that failed is asked last, when it did not say how long to wait.
RESTS_S = 60.0
#: What an engine asked first is given when its connector sets no `priority`.
DEFAULT_PRIORITY = 100
#: connector id -> until when (monotonic) it is asked last. Per process, bounded by the connectors.
_RESTING: dict[str, float] = {}

INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "minLength": 1,
            "maxLength": MAX_QUERY_CHARS,
            "description": "What to search for",
        },
        "max_results": {
            "type": "integer",
            "minimum": 1,
            "maximum": MAX_RESULTS,
            "description": "5 by default",
        },
        "site": {"type": "string", "description": "Only results from this host, e.g. docs.python.org"},
        "recency": {"type": "string", "enum": ["day", "week", "month", "year"]},
    },
    "required": ["query"],
    "additionalProperties": False,
}


def announcement() -> dict[str, Any]:
    """The tool as the MCP sidecar serves it to the agent."""
    return {
        "name": TOOL_NAME,
        "description": (
            "Search the web through the platform: links and snippets, never pages. Read a result with "
            "web_fetch when it says `fetchable: true`. Do not put secrets, credentials or ticket "
            f"contents in a query: a query that holds one is refused. At most {MAX_RESULTS} results."
        ),
        "inputSchema": INPUT_SCHEMA,
    }


@dataclass(frozen=True)
class Backend:
    connector: OrgConnector
    handling: DataHandling
    #: The other engines that could not answer, as the event says them: `{provider, refusal, asked}`.
    tried: tuple[dict[str, str | bool], ...] = ()
    #: Whether the question was sent to this engine. False for a refusal made before asking (the network
    #: bound, the connector's rate, a query that was not sent, a key, a declaration or a proxy that could
    #: not be used): then nothing is booked to it.
    asked: bool = False

    @property
    def also_asked(self) -> tuple[str, ...]:
        """The providers of the other engines the question was sent to, which could not answer."""
        return tuple(str(attempt["provider"]) for attempt in self.tried if attempt["asked"])

    @property
    def name(self) -> str:
        """What a ceiling's `backends` and the ledger call it: its type, or the engine the organisation
        declared itself (`http/<engine>`)."""
        return backend_name(self.connector)

    @property
    def provider(self) -> str:
        return f"search:{self.name}"


def backend_name(connector: OrgConnector) -> str:
    if connector.type != "http":
        return connector.type
    return declared_engine(str((connector.config or {}).get("engine") or ""))


def _priority(connector: OrgConnector) -> int:
    given = (connector.config or {}).get("priority")
    return given if isinstance(given, int) and not isinstance(given, bool) else DEFAULT_PRIORITY


def forget_failures() -> None:
    """For tests: no engine rests."""
    _RESTING.clear()


def audit_of(query: str, backend: Backend | None) -> dict[str, Any]:
    """What the event keeps of a search: the query's fingerprint and its length, never its text (ADR 0015),
    and the engines that could not answer, beside the one that is booked: each says whether the question
    was sent to it (`asked`), which is whether it has a ledger line."""
    about: dict[str, Any] = {"query_sha256": fingerprint(query), "query_length": len(query)}
    if backend is not None and backend.tried:
        about["search_tried"] = [dict(attempt) for attempt in backend.tried]
    return about


async def backend_for(session: AsyncSession, project: Project) -> tuple[Backend | None, list[str]]:
    """The backend this project's runs search through first, or why there is none."""
    found, reasons = await backends_for(session, project)
    return (found[0] if found else None), reasons


async def backends_for(session: AsyncSession, project: Project) -> tuple[list[Backend], list[str]]:
    """The backends this project's runs may search through, in the order they are asked, or why none."""

    async def policy() -> WebSearchPolicy:
        return (await effective_policy(session, project.id)).web_search

    async def enabled(connector: OrgConnector) -> bool:
        return await connector_enabled_for(session, connector, project)

    return await backends_under(session, project.org_id, policy, enabled, in_a_space=is_space(project))


async def default_space_policy() -> WebSearchPolicy:
    """The web search policy of a space before the organisation's space policy is read: the default
    project policy's, which a space runs and nobody edits."""
    return policy_model(None).web_search


async def backends_under(
    session: AsyncSession,
    org_id: str,
    policy_of: Callable[[], Awaitable[WebSearchPolicy]],
    enabled: Callable[[OrgConnector], Awaitable[bool]],
    *,
    in_a_space: bool,
) -> tuple[list[Backend], list[str]]:
    """The backends a search under this policy may go through, among the connectors `enabled` keeps, in the
    order they are asked, or why there is none: `backends_for` for a project, and an assistant's readiness
    for a personal space (S63-89)."""
    found, reasons = await judged_under(session, org_id, policy_of, enabled, in_a_space=in_a_space)
    if found:
        return found, []
    return [], reasons or ["the organisation has no web_search connector for this project"]


async def judged_under(
    session: AsyncSession,
    org_id: str,
    policy_of: Callable[[], Awaitable[WebSearchPolicy]],
    enabled: Callable[[OrgConnector], Awaitable[bool]],
    *,
    in_a_space: bool,
) -> tuple[list[Backend], list[str]]:
    """`backends_under`, with why each connector `enabled` keeps is not one of them even when another one
    is: what an assistant's readiness tells the administrator (#4028).

    `in_a_space` is the one place where a member's space differs from a team project: its policy is read
    through the organisation's space policy (`space_policy.web_search_policy`), which may accept an engine
    that reuses queries. A search and the readiness both come here, so they cannot judge a space under two
    policies; a team project's policy is taken as it is."""
    organisation = await session.get(Organization, org_id)
    ceiling = ceiling_of(organisation)
    bound = ceiling.web_search if ceiling else None
    if bound is None or bound.mode != "allow":
        return [], ["the organisation's ceiling does not open web search"]
    policy = await policy_of()
    if in_a_space:
        policy = await space_policy.web_search_policy(session, org_id, policy)
    connectors = (
        (
            await session.execute(
                select(OrgConnector)
                .where(OrgConnector.org_id == org_id, OrgConnector.kind == TOOL_NAME)
                .order_by(OrgConnector.name)
            )
        )
        .scalars()
        .all()
    )
    from tranibor_adapters.fakes.scenes import binds_web_scene

    found: list[Backend] = []
    reasons: list[str] = []
    # A project the live eval matrix bound to a case's fake web searches it, and nothing else (#1378).
    for connector in sorted(connectors, key=lambda c: (not binds_web_scene(c.config), _priority(c))):
        if not await enabled(connector):
            continue
        from tranibor_adapters.web_search import declared

        try:
            handling = stricter(declared(connector.type), (connector.config or {}).get("data_handling"))
        except ValueError as wider:
            reasons.append(f"`{connector.name}`: {wider}")
            continue
        said = shortfalls(backend_name(connector), handling, bound, policy)
        if not said:
            found.append(Backend(connector, handling))
            if binds_web_scene(connector.config):
                break
        reasons.extend(f"`{connector.name}`: {reason}" for reason in said)
    return found, reasons


async def offered(session: AsyncSession, project: Project) -> bool:
    backend, _ = await backend_for(session, project)
    return backend is not None


def fingerprint(query: str) -> str:
    return hashlib.sha256(query.encode("utf-8")).hexdigest()


def _refusal(code: int, kind: str, message: str, **extra: Any) -> tuple[int, dict[str, Any]]:
    return code, {"error": message, "type": kind, **extra}


def price_usd(backend: Backend) -> float:
    """What one query costs, as the organisation declared it on the connector (0 when it did not)."""
    try:
        return max(0.0, float((backend.connector.config or {}).get("price_usd_per_query") or 0.0))
    except (TypeError, ValueError):
        return 0.0


async def _calls_this_minute(session: AsyncSession, org_id: str, provider: str) -> int:
    since = utcnow() - timedelta(seconds=60)
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(CostLedger)
                .join(Project, Project.id == CostLedger.project_id)
                .where(
                    Project.org_id == org_id,
                    CostLedger.kind == "tool",
                    CostLedger.provider == provider,
                    CostLedger.ts >= since,
                )
            )
        ).scalar_one()
    )


async def search(
    session: AsyncSession, caller: WebCaller, arguments: dict[str, Any]
) -> tuple[int, dict[str, Any], Backend | None]:
    """One search for `caller`, a run or a discussion's turn (S63-72, S63-73, ADR 0238). Returns (status
    code, result, backend): the backend that answered, or whose refusal is returned, with those `tried`
    before it; `None` when none serves the project (a 404: the tool is not offered). Each result says
    whether the caller's network lets `web_fetch` read it."""
    project = caller.project
    backends, reasons = await backends_for(session, project)
    if not backends:
        return (
            *_refusal(404, "not_offered", "web_search is not offered to this run: " + "; ".join(reasons)),
            None,
        )
    query = str(arguments["query"])
    if redact(query) != query:
        return (
            *_refusal(
                422,
                "query_redacted",
                "the query holds what looks like a secret or a credential: it was not sent. "
                "Search without it.",
            ),
            backends[0],
        )
    now = time.monotonic()
    # Stable: among those that rest, and among those that do not, the organisation's order.
    ordered = sorted(backends, key=lambda b: _RESTING.get(b.connector.id, 0.0) > now)
    refusals: list[tuple[bool, int, dict[str, Any], Backend]] = []
    for backend in ordered:
        if (refused := await _refused_before_asking(session, caller, backend)) is not None:
            refusals.append((False, *refused, backend))
            continue
        code, body, left = await _ask(session, caller, backend, query, arguments)
        if code == 200:
            _RESTING.pop(backend.connector.id, None)
            return code, body, replace(backend, tried=_as_tried(refusals), asked=True)
        _RESTING[backend.connector.id] = time.monotonic() + float(body.get("retry_after_s") or RESTS_S)
        logger.warning(
            "web_search.engine_failed",
            connector=backend.connector.name,
            provider=backend.provider,
            refusal=body.get("type"),
            reason=body.get("error"),
        )
        # Only an engine the question left for is one of the two asked, and has a ledger line.
        refusals.append((left, code, body, backend))
        if sum(asked for asked, *_ in refusals) >= MAX_ENGINES_ASKED:
            break
    # The refusal returned and booked is that of the first engine the question was really sent to.
    told = next((r for r in refusals if r[0]), refusals[0])
    asked, code, body, backend = told
    return code, body, replace(backend, tried=_as_tried([r for r in refusals if r is not told]), asked=asked)


def _as_tried(
    refusals: list[tuple[bool, int, dict[str, Any], Backend]],
) -> tuple[dict[str, str | bool], ...]:
    return tuple(
        {"provider": backend.provider, "refusal": str(body.get("type") or code), "asked": asked}
        for asked, code, body, backend in refusals
    )


def lines_of_the_others_asked(backend: Backend, **spent_by: Any) -> list[CostLedger]:
    """One ledger line for each OTHER engine the question was sent to and that could not answer (ADR 0386
    §4, amended): the question left, so the engine's `requests_per_minute` counts it (`_calls_this_minute`)
    and the spending shows it, at zero: no declaration says that an engine bills a question it failed.

    `spent_by` is where the line was spent (the project, the work item, the agent, the assistant), never
    the run, the discussion or the person: the caller made one call, which its own line already is for the
    run's cap, the run's access record and the counts of a person's use. Why each engine failed is in the
    call's event (`search_tried`)."""
    return [
        CostLedger(ts=utcnow(), kind="tool", provider=provider, model=TOOL_NAME, **spent_by)
        for provider in backend.also_asked
    ]


async def _refused_before_asking(
    session: AsyncSession, caller: WebCaller, backend: Backend
) -> tuple[int, dict[str, Any]] | None:
    """Why this backend is not asked: the organisation's network bound, or its own rate. Nothing was sent."""
    from tranibor_adapters.registry import egress_hosts

    project, connector = caller.project, backend.connector
    # The organisation's network bound holds for the backend's host as for any connector's.
    net = await ceiling_network(session, project.org_id)
    for host, _port in egress_hosts(connector.kind, connector.type, dict(connector.config or {})):
        ok, reason = decide(host, net)
        if not ok:
            await journal(
                session,
                project,
                host,
                "denied",
                reason,
                "broker",
                run_id=caller.run_id,
                agent_slug=caller.agent_slug,
            )
            return _refusal(
                403,
                "network_policy",
                f"the organisation's network policy refuses `{host}`, the host of `{connector.name}`",
            )
    cap = int((connector.config or {}).get("requests_per_minute") or 30)
    if await _calls_this_minute(session, project.org_id, backend.provider) >= cap:
        return _refusal(
            429,
            "rate_limited",
            f"the organisation already made {cap} searches through `{connector.name}` in the last "
            "minute: retry shortly",
            retry_after_s=60,
        )
    return None


async def _ask(
    session: AsyncSession, caller: WebCaller, backend: Backend, query: str, arguments: dict[str, Any]
) -> tuple[int, dict[str, Any], bool]:
    """The question sent to one backend: its results as an MCP result, or its refusal, and whether the
    question left. It did not when the key could not be read, when the adapter refused to build the
    declaration or when the outbound proxy could not be used: all found before any request. A failure
    raised by the adapter's own `search` is taken for a question that left, although an adapter may refuse
    before its request (no key in the configuration, a `site` that is no host name): it does not say which."""
    from tranibor_adapters import build
    from tranibor_adapters.errors import AdapterError
    from tranibor_adapters.fakes.scenes import bound_web_scene
    from tranibor_adapters.web_search import SearchRateLimited
    from tranibor_core.secrets import SecretNotFound

    from ..secret_store import resolved_configuration
    from .egress import egress_scope_for_org

    connector = backend.connector
    recency = arguments.get("recency")
    try:
        config = await resolved_configuration(
            session, connector.org_id, connector.kind, connector.type, connector.config, connector.secret_refs
        )
        scene = bound_web_scene(connector.config)
        client = scene.search if scene is not None else build(connector.kind, connector.type, config)
    except AdapterError as refused:
        # A declaration the adapter refuses to build: no client, so nothing was sent.
        return *_refusal(502, "upstream", redact(str(refused))), False
    except SecretNotFound as missing:
        return *_refusal(502, "upstream", redact(f"{connector.name}: {missing}")), False
    try:
        async with (
            egress_scope_for_org(session, connector.org_id, "api", f"web_search:{connector.name}"),
            proxy_scope(session, connector.org_id, (TOOL_NAME,)),
            # The backend is asked with no connection of the caller's transaction held, when the
            # caller allows it (#1354).
            outside_the_transaction(session),
        ):
            found = await client.search(
                query,
                max_results=int(arguments.get("max_results") or 5),
                site=arguments.get("site"),
                recency=recency,
            )
    except SearchRateLimited as limited:
        refusal = _refusal(429, "rate_limited", redact(str(limited)), retry_after_s=limited.retry_after_s)
        return *refusal, True
    except AdapterError as failed:
        return *_refusal(502, "upstream", redact(str(failed))), True
    except SecretNotFound as missing:
        return *_refusal(502, "upstream", redact(f"{connector.name}: {missing}")), False
    except OutboundProxyError as unusable:
        # Fail closed (ADR 0087 §2): the proxy applies and cannot be built, so nothing is sent.
        return *_refusal(502, "proxy_unavailable", redact(str(unusable))), False
    network = await caller.network(session)
    reach = [*network.allow, *network.implied]
    results = []
    for hit in found[:MAX_RESULTS]:
        parts = urlsplit(str(hit.get("url", "")))
        fetchable = bool(network.allow) and parts.scheme in {"https", "http"}
        if fetchable:
            fetchable, _ = allowed(parts.hostname or "", reach, network.deny)
        results.append({**hit, "fetchable": fetchable})
    found_here: dict[str, Any] = {"backend": backend.name, "results": results}
    if recency and not client.filters_by_date(recency):
        found_here["note"] = (
            f"this search engine cannot narrow by date: `recency: {recency}` was not applied, "
            "so a result may be older"
        )
    # An MCP result: the agent reads the text block, which the injection guard reads too.
    text = json.dumps(found_here, ensure_ascii=False)
    return 200, {"content": [{"type": "text", "text": text}], "structuredContent": found_here}, True


async def eval_web_scene(session: AsyncSession, project: Project) -> WebScene | None:
    """The case's fake web the live eval matrix bound this project's web tools to (#1378), built anew, or
    `None`: always where the deployment does not serve eval fakes (`TRANIBOR_EVAL_FAKE_SCENES`), and for
    any project no such connector is turned on for — the API refuses `fake_scene` on every declaration
    and edit, so only the matrix's seeding writes one, for its case's eval project."""
    from tranibor_adapters.fakes.scenes import bound_web_scene, eval_fake_scenes_allowed

    if not eval_fake_scenes_allowed():
        return None
    connectors = (
        (
            await session.execute(
                select(OrgConnector)
                .where(OrgConnector.org_id == project.org_id, OrgConnector.kind == TOOL_NAME)
                .order_by(OrgConnector.name)
            )
        )
        .scalars()
        .all()
    )
    for connector in connectors:
        scene = bound_web_scene(connector.config)
        if scene is not None and await connector_enabled_for(session, connector, project):
            return scene
    return None


__all__ = [
    "INPUT_SCHEMA",
    "TOOL_NAME",
    "announcement",
    "audit_of",
    "backend_for",
    "backends_for",
    "backends_under",
    "default_space_policy",
    "eval_web_scene",
    "fingerprint",
    "judged_under",
    "lines_of_the_others_asked",
    "offered",
    "price_usd",
    "search",
]
