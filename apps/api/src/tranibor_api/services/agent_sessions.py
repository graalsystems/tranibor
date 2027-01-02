# SPDX-License-Identifier: Apache-2.0
"""A person talking to a prompt agent directly (S41-09, ADR 0080 §10): a session, next to runs.

A session opens on its first response. It resolves the version the project is served (its pin, its
channel, its overrides), resolves the model, reserves from the same budgets as a run (the caller's
cap, the agent's, the project's day, the organisation's month) and mints ONE gateway key at that
amount. The key is sealed in the secret store, never returned; its `gateway_keys` row is named
`session:<id>`, so `open_reservations` counts it while it lives, like a run's key.

Each response runs the prompt loop of a workflow step (`tranibor_core.prompt_loop`) on the session's
history: the agent's instructions, its model, the read tools its `mcp_servers` grant in the project.
A write or an approval tool is not offered in a session: it is a governed action that needs a work
item. Every tool call goes through the courtier, the injection guard and the ledger, as a run's.
Neither a model call nor a tool call holds a database connection while it is answered (#1376).

Closing (by its person, at its expiry, or when the gateway refuses the key for budget) reads the
key's spend, books it in the ledger with `session_id`, revokes the key and forgets its secret. It is
idempotent: a session closed twice is closed once.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, cast
from uuid import uuid4

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.registry import fakes_enabled
from tranibor_contracts import ModelProfile, ProjectConfig
from tranibor_core import GatewayModel, ModelResolutionError, ModelResolver, Spend, utcnow
from tranibor_core.context_breakdown import EVENT as CONTEXT_BREAKDOWN
from tranibor_core.context_breakdown import ContextMeter
from tranibor_core.domain import aware
from tranibor_core.permissions import model_refusal
from tranibor_core.prompt_loop import LoopOutcome, LoopRequest, run_loop
from tranibor_core.tool_answer import render_text

from ..config import get_settings
from ..db.models import (
    AgentSessionEvent,
    AgentSessionRecord,
    ConversationAction,
    GatewayKeyRow,
    ModelCatalogueRow,
    Organization,
    Project,
    User,
)
from ..db.session import (
    allow_release_during_calls,
    outside_the_transaction,
    release_allowed,
    release_connection,
)
from ..errors import ApiError, conflict, unprocessable
from ..logging import get_logger
from ..schemas.agent_sessions import (
    AgentOutputMessage,
    AgentOutputText,
    AgentResponse,
    AgentResponseError,
    AgentResponseUsage,
    AgentSession,
    AgentSessionEventDto,
)
from ..secret_store import get_secret_store
from .confidential import unfiltered
from .conversation_steps import Emit, finished, note_proposal, observing, shown
from .discussion_images import image_writer
from .discussion_mentions import MENTIONS_KEY, for_the_model
from .identity_exchange import SERVICE, USER_CONSENT, USER_EXCHANGE, Acting
from .model_stream import OnDelta, StreamRefused, stream_completion
from .permission_rules import levels_for
from .usage_activity import record_activity

if TYPE_CHECKING:
    from tranibor_adapters.base import GatewayAdapter
    from tranibor_core.policy import PolicyEngine

    from ..rbac import Principal
    from ..schemas import AgentSpec
    from .broker import BrokerTool

log = get_logger(__name__)

#: How long a session lives: its key's TTL, and when the next open in its project sweeps it.
SESSION_TTL_S = 3600
#: What a session may spend when its caller names no cap (USD); the project's budgets still bind.
DEFAULT_SESSION_USD = 1.0
#: A session's turns per response when its agent names none.
DEFAULT_MAX_TURNS = 20
#: The `gateway_keys.run_id` of a session's key.
KEY_PREFIX = "session:"

SessionRuntime = Literal["prompt", "voice", "socket"]


@dataclass(frozen=True, slots=True)
class ConversationTerms:
    """What makes a session a conversation (ADR 0134): it holds no key of its own, each turn mints one."""

    max_usd: float
    idle_close_minutes: int
    context: dict[str, Any] | None = None
    installation_id: str | None = None
    max_turns: int | None = None
    retention_days: int | None = None
    scope_kind: str = "organisation"
    scope_ref: str | None = None
    #: Answered by the organisation's gateway, never by a person's runner (an app's discussion, S112-46).
    platform_only: bool = False


_DOORS: dict[str, str] = {"prompt": "/responses", "voice": "/realtime", "socket": "/realtime"}
#: The runtimes each door serves: a hosted agent answers on `/responses` too, from its pod (S41-11),
#: and on `/realtime` when its container serves `invocations_ws` (S41-21).
_SERVED: dict[str, set[str]] = {"prompt": {"prompt", "hosted"}, "voice": {"voice"}, "socket": {"hosted"}}
#: The reasons a session ends that are not failures; `agent_stopped`: its agent was stopped by a
#: person (ADR 0142 §4), a decision, not a failure.
_CLEAN_ENDS = {"closed", "expired", "max_minutes", "idle", "caller_gone", "agent_closed", "agent_stopped"}

#: The gateway's own words for a spent key, as `tranibor_runner.budget` reads them.
_BUDGET_SIGNATURES = ("budget_exceeded", "budgetexceedederror", "exceededbudget", "budget has been exceeded")

#: Tests and `TRANIBOR_FAKES` put their gateway and model transport here.
_OVERRIDES: dict[str, Any] = {}


def set_session_gateway(gateway: GatewayAdapter | None) -> None:
    """For tests and the fakes: the gateway sessions mint, read and revoke at (`None` forgets it)."""
    _OVERRIDES.pop("gateway", None)
    if gateway is not None:
        _OVERRIDES["gateway"] = gateway


def set_model_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    """For tests: the transport the model calls of a session go through (`None` forgets it)."""
    _OVERRIDES.pop("transport", None)
    if transport is not None:
        _OVERRIDES["transport"] = transport


async def session_gateway(
    session: AsyncSession, org_id: str, model: str | None = None, *, settling: bool = False
) -> GatewayAdapter:
    if "gateway" in _OVERRIDES:
        found: GatewayAdapter = _OVERRIDES["gateway"]
        return found
    if fakes_enabled():
        # One fake for the process: a key minted at open must be the one read and revoked at close.
        from tranibor_adapters.fakes import FakeGateway

        return _OVERRIDES.setdefault("gateway", FakeGateway())  # type: ignore[no-any-return]
    if model is not None:
        # A model whose catalogue entry names a provider runs through it, and through no other (ADR 0258).
        from .gateway import deployment_gateway
        from .model_providers import build_gateway, open_key, provider_for_model, serves_through_gateway

        provider = await provider_for_model(session, org_id, model, settling=settling)
        if provider is not None and serves_through_gateway(provider):
            # The provider's models are routed by the embedded gateway (ADR 0350 §4): the key is the
            # gateway's own, never one minted at the provider.
            return deployment_gateway()
        if provider is not None:
            key = open_key(provider)
            if key is None:
                raise conflict(f"the provider `{provider.name}` has no key")
            return build_gateway(provider, key)  # type: ignore[no-any-return]
    from .gateway import org_gateway

    return await org_gateway(session, org_id)


def secret_name(session_id: str) -> str:
    return f"agent-session/{session_id}/key"


class _ModelRefused(Exception):  # noqa: N818 - a refusal of the model, said in the response
    def __init__(self, status: int, text: str) -> None:
        super().__init__(f"the model answered {status}: {text[:300]}")


def budget_refusal(text: str) -> bool:
    lowered = text.lower()
    return any(signature in lowered for signature in _BUDGET_SIGNATURES)


# ───────────────────────────── opening ─────────────────────────────


async def open_session(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    agent_slug: str,
    project: Project,
    *,
    max_usd: float | None,
    runtime: SessionRuntime = "prompt",
    conversation: ConversationTerms | None = None,
) -> AgentSessionRecord:
    """A new session of the agent in the project: its version, its model, its reservation, its key.

    `runtime` is the door it opens at: `prompt` on `/responses`, `voice` on `/realtime` (S41-10),
    `socket` on `/realtime` for a hosted agent's own socket (S41-21). With `conversation`, the session is a
    durable conversation (S63-04): no reservation and no key here, each turn reserves and mints its own."""
    from .agents import AgentUnavailable, resolve_agent

    await sweep_expired(session, project.id)
    try:
        resolved = await resolve_agent(session, organisation.id, project.id, agent_slug)
    except AgentUnavailable as refusal:
        raise conflict(str(refusal)) from refusal
    spec = resolved.spec
    kind = spec.runtime.kind if spec.runtime is not None else None
    # Where a conversation's turns run is decided before a gateway is asked anything (S89-34, ADR 0262 §11).
    placement: str | None = None
    if conversation is not None and not conversation.platform_only:
        from . import conversation_placement

        placement = await conversation_placement.decide(
            session, project, spec, environment=get_settings().env, owner_user_id=principal.user_id
        )
    if conversation is not None and kind != "prompt":
        raise unprocessable(
            f"`{agent_slug}` is not a prompt agent (runtime `{kind or 'none'}`): a conversation needs one",
            [{"loc": ["agent", "runtime"], "msg": f"runtime `{kind or 'none'}` has no conversation"}],
        )
    if kind not in _SERVED[runtime]:
        raise unprocessable(
            f"`{agent_slug}` is not a {runtime} agent (runtime `{kind or 'none'}`): "
            f"only a {' or '.join(sorted(_SERVED[runtime]))} agent answers on `{_DOORS[runtime]}`",
            [{"loc": ["agent", "runtime"], "msg": f"runtime `{kind or 'none'}` has no session here"}],
        )
    if kind == "hosted":
        from .agent_hosted_sessions import hosted_protocol

        protocols = list(getattr(spec.runtime, "protocols", []) or [])
        if runtime == "socket" and "invocations_ws" not in protocols:
            raise unprocessable(
                f"`{agent_slug}` does not serve `invocations_ws`: a session reaches it on `/responses`",
                [{"loc": ["agent", "runtime", "protocols"], "msg": "no socket to relay"}],
            )
        if runtime == "prompt" and hosted_protocol(spec) is None:
            raise unprocessable(
                f"`{agent_slug}` serves only `invocations_ws`: a session reaches it on `/realtime`",
                [{"loc": ["agent", "runtime", "protocols"], "msg": "no protocol `/responses` speaks"}],
            )
    # A voice session lives as long as its agent lets it speak, its key with it.
    ttl_s = max(SESSION_TTL_S, getattr(spec.runtime, "max_session_minutes", 0) * 60 + 60)
    gateway: GatewayAdapter | None
    model: Any
    if placement == "personal_runner":
        # The vendor's CLI on its owner's runner calls its provider itself: no gateway is asked, no model of
        # the gateway's is listed, and the model is the provider's own id (ADR 0264 §3).
        gateway = None
        model = await conversation_placement.resolve_model(session, project, spec)
    else:
        config = ProjectConfig.model_validate(project.config or {})
        gateway = await session_gateway(session, organisation.id)
        model = await resolve_model(session, organisation.id, gateway, spec, config, project=project.slug)
        gateway = await session_gateway(session, organisation.id, model.litellm_model)
    # The model gateway answers to the permission rules too (ADR 0257).
    if (
        model_refused := model_refusal(
            await levels_for(
                session,
                project,
                {"permissions": spec.permissions.model_dump(mode="json")} if spec.permissions else None,
            ),
            model.litellm_model,
        )
    ) is not None:
        raise unprocessable(model_refused, [{"loc": ["agent", "model"], "msg": model_refused}])
    # And to the data its agent can reach (ADR 0351), before any key: `off` costs nothing.
    if (
        data_refused := await _data_class_refusal(
            session, organisation, project, resolved, model, conversation=conversation
        )
    ) is not None:
        raise unprocessable(data_refused, [{"loc": ["agent", "model"], "msg": data_refused}])
    # A voice session is measured by its relay (S41-15): its prices are settled before any key.
    terms = (
        await _voice_terms(session, organisation.id, gateway, model.litellm_model)
        if runtime == "voice" and gateway is not None
        else {}
    )

    record = AgentSessionRecord(
        id=str(uuid4()),
        org_id=organisation.id,
        project_id=project.id,
        agent_slug=resolved.agent.slug,
        agent_version=resolved.version,
        user_id=principal.user_id,
        status="open",
        model=model.litellm_model,
        messages=[{"role": "system", "content": spec.instructions}] if spec.instructions else [],
        responses=0,
        tool_calls=0,
        cost_usd=0.0,
        expires_at=utcnow() + timedelta(seconds=ttl_s),
    )
    if conversation is not None:
        now = utcnow()
        record.kind = "conversation"
        record.placement = placement
        record.installation_id = conversation.installation_id
        record.context = conversation.context
        record.scope_kind = conversation.scope_kind
        record.scope_ref = conversation.scope_ref
        record.resolved_subjects = []
        record.agent_revision = resolved.version
        record.turns = 0
        record.max_usd = conversation.max_usd
        record.idle_close_minutes = conversation.idle_close_minutes
        record.max_turns = conversation.max_turns
        record.retention_days = conversation.retention_days
        record.last_activity_at = now
        record.expires_at = now + timedelta(minutes=conversation.idle_close_minutes)
        session.add(record)
        await session.flush()
        await journal(
            session,
            record,
            "conversation.opened",
            {
                "model": record.model,
                "agent_revision": resolved.version,
                "max_usd": conversation.max_usd,
                "placement": placement,
            },
        )
        return record
    assert gateway is not None  # only a conversation on a runner has none, and it returned above
    session.add(record)
    await session.flush()
    reservation = await reserve_budget(session, organisation.id, project, resolved.agent.slug, spec, max_usd)
    from .budgets import DEFAULT_FLOOR_USD

    if reservation.below(DEFAULT_FLOOR_USD):
        raise ApiError(409, "Budget exhausted", f"the session does not open: {reservation.describe()}")

    key = await mint_key(
        session,
        gateway,
        record,
        project,
        budget_usd=reservation.usd,
        ttl_s=ttl_s,
        run_id=f"{KEY_PREFIX}{record.id}",
        realtime=runtime == "voice",
    )
    record.gateway_key_id = key.key_id
    await get_secret_store().put(
        session, organisation.id, secret_name(record.id), str(key.key), principal.email
    )
    await journal(
        session,
        record,
        "session.opened",
        {"model": record.model, "reserved_usd": reservation.usd, "bound_by": reservation.bound_by, **terms},
    )
    if runtime != "prompt":
        # What is said on a voice session or a socket passes no route: its opening is the person's action.
        await record_activity(session, organisation.id, principal.user_id)
    log.info(
        "agent_session.opened",
        project=project.slug,
        agent=record.agent_slug,
        session_id=record.id,
        reserved_usd=reservation.usd,
    )
    return record


async def _data_class_refusal(
    session: AsyncSession,
    organisation: Organization,
    project: Project,
    resolved: Any,
    model: Any,
    *,
    conversation: ConversationTerms | None,
) -> str | None:
    """The data policy's verdict on the session's model (S106-13): the class of what the agent version can
    reach in the project, a conversation's with its installation's needs."""
    from .data_class_check import data_class_refusal
    from .data_reach import conversation_reach, reach_of

    async def reach() -> Any:
        if conversation is not None:
            return await conversation_reach(
                session,
                organisation,
                project,
                resolved.agent,
                version=resolved.version,
                spec=resolved.spec,
                installation_id=conversation.installation_id,
            )
        return await reach_of(
            session, organisation, project, resolved.agent, version=resolved.version, spec=resolved.spec
        )

    return await data_class_refusal(
        session,
        organisation,
        model_name=model.litellm_model,
        provider_model=getattr(model, "provider_model", None),
        reach=reach,
        where={
            "site": "conversation.open" if conversation is not None else "agent_session.open",
            "project": project.slug,
            "project_id": project.id,
            "subject": resolved.agent.slug,
            "agent": resolved.agent.slug,
            "agent_version": resolved.version,
        },
    )


def project_team(project_id: str) -> str:
    """The gateway team of a project, the one its runs' keys join (`provisioning.project_team_id`)."""
    return f"choregos-{project_id}"


async def mint_key(  # noqa: PLR0913 - a key's terms, one by one
    session: AsyncSession,
    gateway: GatewayAdapter,
    record: AgentSessionRecord | None,
    project: Project,
    *,
    budget_usd: float,
    ttl_s: int,
    run_id: str,
    realtime: bool = False,
    question_to: str | None = None,
) -> Any:
    """A gateway key for the session's model at `budget_usd`, with its `gateway_keys` row named `run_id`
    (`session:<id>`, or `turn:<id>:<n>` for a conversation's turn): the project's team, the guard's mark,
    and the gateway's realtime routes for a voice session only. `question_to`: a question of the platform
    about the discussion, to this model instead, on a key that names neither the person nor the discussion
    (`record` may be `None`)."""
    from tranibor_core.policy import PolicyEngine

    from .definitions import effective_policy

    models: list[str]
    key_metadata: dict[str, Any]
    team_id = None
    policy = await effective_policy(session, project.id)
    if (daily := PolicyEngine(policy).daily_budget()) is not None:
        team_id = await gateway.ensure_team(project_team(project.id), daily)
    if question_to is not None:
        models, key_metadata = [question_to], {"project": project.slug}
    else:
        assert record is not None, "a turn's key is a discussion's"
        models = [record.model]
        key_metadata = {
            "project": project.slug,
            "agent": record.agent_slug,
            "agent_version": record.agent_version,
            "session_id": record.id,
            "user": record.user_id,
        }
    from tranibor_adapters.base import REALTIME_METADATA_KEY, llm_guard_plan

    if realtime:
        key_metadata[REALTIME_METADATA_KEY] = "allow"
    mask, unguarded = llm_guard_plan(policy.sandbox, gateway)
    if mask:
        # The gateway's guard masks secrets for this key, as for a run's (ADR 0084).
        from tranibor_core.llm_guardrail import GUARD_METADATA_KEY, GUARD_REDACT

        if unguarded is not None:
            raise unprocessable(
                unguarded, [{"loc": ["policy", "sandbox", "llm_security_analyzer"], "msg": unguarded}]
            )
        key_metadata[GUARD_METADATA_KEY] = GUARD_REDACT
    from tranibor_core.content_guard import pii_metadata
    from tranibor_core.llm_guardrail import PII_METADATA_KEY

    if policy.content is not None and (pii := pii_metadata(policy.content)):
        key_metadata[PII_METADATA_KEY] = pii  # the gateway masks or blocks personal data (ADR 0257 §7)
    key = await gateway.mint_key(
        key_metadata,
        budget_usd=budget_usd,
        ttl_s=ttl_s,
        models=models,
        team_id=team_id,
    )
    session.add(
        GatewayKeyRow(
            key_id=key.key_id,
            run_id=run_id,
            project_id=project.id,
            budget_usd=budget_usd,
            expires_at=key.expires_at,
        )
    )
    return key


#: The profile a conversation's chosen model is resolved through when its name is not a `<provider>/<id>`.
_CHOSEN_PROFILE = "conversation-choice"


async def resolve_model(
    session: AsyncSession,
    org_id: str,
    gateway: GatewayAdapter,
    spec: AgentSpec,
    config: ProjectConfig,
    *,
    project: str,
    chosen: str | None = None,
) -> Any:
    """The model a response of `spec` calls, in the project `config`; `project` is that project row's slug,
    for its grants (ADR 0384), never read from the configuration. `chosen` is the model a person chose
    for a conversation (S63-92, ADR 0327), over the version's, checked by the same catalogue."""
    from .gateway import org_brings_its_gateway, org_gateway_url
    from .model_catalogue import load_policy

    resolver = ModelResolver(
        # The session's key comes from the organisation's gateway: its models are called there (ADR 0109).
        gateway_url=await org_gateway_url(session, org_id) or get_settings().gateway_url,
        gateway_models=await gateway.list_models(),
        catalogue=await load_policy(session, org_id, project=project),
        # The routes of the providers served through the gateway live in the deployment's (ADR 0350).
        gateway_carries_routes=not await org_brings_its_gateway(session, org_id),
    )
    requested = spec.model or "profile:by_size"
    if chosen is not None:
        requested, config = _as_requested(chosen, config)
    try:
        return resolver.resolve(requested, project=config, backend="prompt", effort=spec.effort)
    except ModelResolutionError as refusal:
        raise unprocessable(str(refusal), [{"loc": ["agent", "model"], "msg": str(refusal)}]) from refusal


def _as_requested(name: str, config: ProjectConfig) -> tuple[str, ProjectConfig]:
    """A model's name as the resolver reads it: a `<provider>/<id>` is direct; any other name the gateway
    routes (an alias without a slash) goes through a profile of its own, never through a project profile or
    an organisation tier that happens to share it."""
    if "/" in name:
        return name, config
    chosen = ModelProfile(litellm_model=name)
    models = config.models.model_copy(
        update={"profiles": {**config.models.profiles, _CHOSEN_PROFILE: chosen}}
    )
    return f"profile:{_CHOSEN_PROFILE}", config.model_copy(update={"models": models})


async def _voice_terms(
    session: AsyncSession, org_id: str, gateway: GatewayAdapter, name: str
) -> dict[str, Any]:
    """The prices and the per-minute rate a voice session of the model `name` is measured and capped
    at, as `session.opened` keeps them; a model with no audio price opens none."""
    from .realtime_spend import realtime_prices

    listed = [m for m in await gateway.list_models() if name in (m.model_name, m.litellm_model)]
    model = listed[0] if listed else GatewayModel(model_name=name, litellm_model=name)
    row = (
        (
            await session.execute(
                select(ModelCatalogueRow).where(
                    ModelCatalogueRow.org_id == org_id,
                    ModelCatalogueRow.model_name.in_({model.model_name, model.litellm_model}),
                )
            )
        )
        .scalars()
        .first()
    )
    prices = realtime_prices(model, row)
    if prices is None:
        message = (
            f"the gateway gives `{model.model_name}` no audio price, and the catalogue no price override: "
            "a voice session it could not measure does not open"
        )
        raise unprocessable(message, [{"loc": ["agent", "model"], "msg": "no realtime price"}])
    return {"prices": prices.as_payload(), "max_usd_per_minute": row.max_usd_per_minute if row else None}


async def _organisation_month(session: AsyncSession, org_id: str, since: datetime) -> float:
    """What the organisation spent since `since`, plus its open reservations: the one place a session's or a
    turn's monthly cap sums it. An app's turn is behind the wall by project and sees one customer's."""
    from .apps.organisation_spend import spent_and_reserved

    return await spent_and_reserved(session, org_id, since)


async def reserve_budget(
    session: AsyncSession,
    org_id: str,
    project: Project,
    agent_slug: str,
    spec: AgentSpec,
    max_usd: float | None,
    extra_caps: dict[str, float] | None = None,
) -> Any:
    """The smallest of what is left under every cap that applies, as `prepare_stage` reads it.

    `extra_caps` are further remainders the caller computed (an assistant's person and installation
    months, S63-15), named as `bound_by` should report them."""
    from tranibor_core.policy import PolicyEngine

    from .agents import spend_this_month, spend_today
    from .budgets import (
        lock_budget_scopes,
        open_reservations,
        project_spent_since,
        reserve,
        start_of_day,
        start_of_month,
    )
    from .definitions import ceiling_of, effective_policy

    engine = PolicyEngine(await effective_policy(session, project.id))
    ceiling = ceiling_of(await session.get(Organization, org_id))
    org_cap = ceiling.budgets.monthly_org_usd if ceiling is not None else None
    budget = spec.budget
    scopes = []
    if engine.daily_budget() is not None:
        scopes.append(f"project:{project.id}")
    if org_cap is not None:
        scopes.append(f"org:{org_id}")
    if budget.daily_usd is not None or budget.monthly_usd is not None:
        scopes.append(f"agent:{org_id}:{agent_slug}")
    await lock_budget_scopes(session, scopes)

    left: dict[str, float | None] = {
        "session": max_usd if max_usd is not None else DEFAULT_SESSION_USD,
        "agent_run": budget.run_usd,
    }
    async with unfiltered(session):  # a cap counts every spend, a confidential project's too
        if budget.daily_usd is not None:
            left["agent_day"] = budget.daily_usd - await spend_today(session, org_id, agent_slug)
        if budget.monthly_usd is not None:
            left["agent_month"] = budget.monthly_usd - await spend_this_month(session, org_id, agent_slug)
        if (day := engine.daily_budget()) is not None:
            left["project_day"] = (
                day
                - await project_spent_since(session, project.id, start_of_day())
                - await open_reservations(session, project_id=project.id)
            )
        if org_cap is not None:
            left["org_month"] = org_cap - await _organisation_month(session, org_id, start_of_month())
    left.update(extra_caps or {})
    # A member's space (ADR 0348 §6): the organisation's audience, and the person's month across the space.
    from . import space_policy

    rungs, refusal = await space_policy.spend_rungs(session, project, lock=True)
    if refusal is not None:
        raise ApiError(409, "Spend refused", refusal, extra={"code": "space_spend_refused"})
    left.update(rungs)
    return reserve(left)


# ───────────────────────────── responding ─────────────────────────────


async def _effort_writer(
    session: AsyncSession, record: AgentSessionRecord, spec: AgentSpec, project: Project
) -> Callable[[dict[str, Any]], None]:
    """ADR 0255: the version's effort, or the conversation's over it, reaches the model as the provider's own
    parameter. A model that does not reason runs at `auto` (the resolver says so) and nothing is sent."""
    if not spec.effort or spec.effort == "auto":
        return lambda body: None
    from tranibor_core.effort import apply_to_body

    from .conversation_models import grants_context

    ref = (
        await resolve_model(
            session,
            record.org_id,
            await session_gateway(session, record.org_id),
            spec,
            ProjectConfig.model_validate(project.config or {}),
            # ADR 0389: the parameter is shaped for the model called, which a grant may admit (ADR 0384).
            project=await grants_context(session, record, project),
            chosen=record.model if record.reduced_from else record.model_choice,
        )
    ).to_ref()
    applied, model = str(ref.params.get("effort")), ref.provider_model or ref.litellm_model

    def write(body: dict[str, Any]) -> None:
        apply_to_body(body, applied, model, "chat")

    return write


async def respond(  # noqa: PLR0913 - the turn's terms, one by one
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    inputs: list[str],
    *,
    turn_key: str | None = None,
    on_delta: OnDelta | None = None,
    emit: Emit | None = None,
    wants: frozenset[str] = frozenset(),
    images: Sequence[str] = (),
    mentions: Sequence[dict[str, Any]] = (),
) -> AgentResponse:
    """One response of the session: the person's input, the agent's loop, what it said. `images`: the ids of
    the discussion's images the last input attaches (S63-93); a model that reads images is shown them.

    No connection of the request is held while the model or a tool answers (#1376): the request's
    transaction commits before each call leaves (`outside_the_transaction`), and what the call
    brings back is written in the next one, in the same scope. So the journal commits turn by turn —
    a call that was made, and paid on the key, stays written when the response then fails —, while
    the history (`record.messages`) and the response's own line commit together at its end: a
    response that failed half-way leaves no half of a turn in what the next one sends the model."""
    from .agents import resolve_agent

    if record.status != "open" or aware(record.expires_at) <= utcnow():  # type: ignore[operator]
        if record.status == "open":
            from ..db.session import release_connection

            await close_session(session, record, reason="expired")
            # The close revoked the key at the gateway: its rows are committed before the refusal
            # below, which rolls the request's transaction back (#1409).
            await release_connection(session)
        raise conflict(f"session {record.id} is {record.status} ({record.reason}): open a new one")
    if record.kind == "session":  # a conversation's turn was counted when it was claimed (`claim_turn`)
        await record_activity(session, record.org_id, record.user_id)
    resolved = await resolve_agent(
        session, record.org_id, project.id, f"{record.agent_slug}@{record.agent_version}"
    )
    spec: AgentSpec = resolved.spec
    if record.effort:  # the conversation's own choice wins over the version's (ADR 0255)
        spec = spec.model_copy(update={"effort": record.effort})
    runtime = spec.runtime
    if runtime is not None and runtime.kind == "hosted":
        from .agent_hosted_sessions import respond_hosted

        return await respond_hosted(session, record, project, spec, inputs)
    # What the request wrote so far (the session it opened, its reservation, the input) need not wait
    # for the model's answer to be kept: the first call commits it, and releases the budget's lock.
    allow_release_during_calls(session)
    key = await _gateway_key(session, record, turn_key)
    from .conversation_toolset import turn_toolset

    messages = list(record.messages or [])
    named = mentions if inputs else ()  # S109-05: a skill this message names is served from this turn on
    toolset = await turn_toolset(session, record, spec, project, messages, by_index=True, mentions=named)
    tools, extras = toolset.tools, toolset.extras
    for text in inputs:
        messages.append({"role": "user", "content": text})
        await journal(session, record, "input.text", {"text": text[:2000]})
    if mentions and inputs:
        messages[-1][MENTIONS_KEY] = list(mentions)  # S63-170: what the message names, kept with it
    # S63-93: a message that names images carries them as image parts, for a model that reads them.
    sends_images = await image_writer(session, record, messages, images)
    response_id = f"resp_{uuid4().hex}"
    from .gateway import org_gateway_url

    # The gateway the session's key was minted on (ADR 0109): the organisation's own, else the deployment's.
    gateway_url = await org_gateway_url(session, record.org_id) or get_settings().gateway_url
    #: What the response asked for, said when its booking fails after the calls were made.
    made = {"model_calls": 0, "tool_calls": 0}
    sends_effort = await _effort_writer(session, record, spec, project)

    from .conversation_turns import cancel_if_requested

    async def complete(body: dict[str, Any]) -> dict[str, Any]:
        await cancel_if_requested(session, record)  # a turn asked to stop ends before its next call
        from .conversation_platform_reads import focused

        body = focused(
            body, extras.focus, bool(extras.reads)
        )  # S63-45: the focus card is the last message of every call
        body = for_the_model(sends_images(body))
        # Up to 300 s: the request's transaction does not wait for it on a pooled connection.
        sends_effort(body)
        async with (
            outside_the_transaction(session),
            httpx.AsyncClient(transport=_OVERRIDES.get("transport"), timeout=300) as http,
        ):
            made["model_calls"] += 1
            # S63-158: every call streams, with or without a listener, so the 300 s counts between two
            # chunks and not over the whole generation (a 32 000-token answer takes 250 to 320 s).
            try:
                return await stream_completion(
                    http,
                    f"{gateway_url.rstrip('/')}/chat/completions",
                    body,
                    {"Authorization": f"Bearer {key}"},
                    on_delta,
                )
            except StreamRefused as refused:
                raise _ModelRefused(refused.status, refused.text) from refused

    # S63-52: a conversation shows its work (steps, numbered sources, proposals) and journals it as labels.
    observer = observing(
        record, session, extras, emit, wants, connector_tools=tools, connector_names=toolset.connector_names()
    )

    dispatch = _dispatcher(session, record, project, toolset)
    offered = toolset.loop_tools

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        await cancel_if_requested(session, record)
        turn_calls = made["tool_calls"]  # the calls of THIS turn so far: what the cap counts (S63-41)
        made["tool_calls"] += 1
        return await shown(observer, name, arguments, functools.partial(dispatch, turn_calls=turn_calls))

    async def on_event(type_: str, payload: dict[str, Any]) -> None:
        await journal(session, record, type_, payload)

    from .model_catalogue import max_input_tokens_of

    # What fills the context, per call (ADR 0141 §3, §5): numbers only, numbered across the session.
    meter = ContextMeter(
        on_event,
        model=record.model,
        source="loop",
        max_input_tokens=await max_input_tokens_of(session, record.org_id, record.model),
        first_call=await _calls_so_far(session, record) + 1,
    )
    outcome: LoopOutcome | None = None
    error: AgentResponseError | None = None
    try:
        try:
            outcome = await run_loop(
                LoopRequest(
                    model=record.model,
                    max_turns=spec.limits.max_turns or DEFAULT_MAX_TURNS,
                    max_output_tokens=getattr(runtime, "max_output_tokens", None),
                    tool_choice=cast(
                        Literal["auto", "required", "none"], getattr(runtime, "tool_choice", "auto")
                    ),
                    response_format=cast(
                        Literal["text", "json_object"], getattr(runtime, "response_format", "text")
                    ),
                    # ADR 0283: the next turn sends this history again, up to the focus card.
                    cache_history=True,
                ),
                messages,
                offered,
                complete,
                toolset.loading(session, record, offered, call_tool),
                on_event=on_event,
                on_call=meter.observe,
            )
        except (_ModelRefused, httpx.HTTPError, ValueError) as exc:
            code = "budget_exceeded" if budget_refusal(str(exc)) else "model_error"
            error = AgentResponseError(code=code, message=str(exc)[:500])
        await meter.close()
        await finished(observer, outcome.text if outcome is not None else "")
        return await _book_the_response(session, record, response_id, messages, outcome, error)
    except Exception as failure:
        # Calls were made (and the journal may hold their lines) but the response is not booked:
        # said here, with what it had asked for, besides the 500 the caller gets.
        log.warning(
            "agent_session.response_not_booked",
            session_id=record.id,
            project=project.slug,
            response_id=response_id,
            error=type(failure).__name__,
            **made,
        )
        raise


def _dispatcher(
    session: AsyncSession, record: AgentSessionRecord, project: Project, toolset: Any
) -> Callable[..., Awaitable[str]]:
    """One tool call of the turn: the toolset's, as the model reads it back."""

    async def dispatch(name: str, arguments: dict[str, Any], *, turn_calls: int) -> str:
        return str(await toolset.call(session, record, project, name, arguments, turn_calls=turn_calls))

    return dispatch


async def _gateway_key(session: AsyncSession, record: AgentSessionRecord, turn_key: str | None) -> str:
    """The key a response calls the model with: a conversation's turn has its own, minted for that turn
    alone and never in the secret store; a session's is sealed under the session."""
    if turn_key is not None:
        return turn_key
    keys = await get_secret_store().get_many(session, record.org_id, [secret_name(record.id)])
    return keys.get(secret_name(record.id), "")


async def _book_the_response(
    session: AsyncSession,
    record: AgentSessionRecord,
    response_id: str,
    messages: list[dict[str, Any]],
    outcome: LoopOutcome | None,
    error: AgentResponseError | None,
) -> AgentResponse:
    """What a response keeps once its last call answered: the history, the count, its line and the
    close of a spent key, in one transaction committed here, in the scope the calls left with."""
    if outcome is not None and outcome.status == "max_turns":
        error = AgentResponseError(
            code="max_turns", message=f"stopped after {outcome.turns} model calls without an answer"
        )
    if outcome is not None and outcome.status == "output_cut":
        # Named, never an empty `completed` (found in production on 2026-12-21): the answers were too long.
        error = AgentResponseError(
            code="output_cut",
            message=f"stopped after {outcome.cuts} answers cut at the output limit ({outcome.cut_at} tokens)",
        )
    record.messages = messages
    record.responses += 1
    text = outcome.text if outcome is not None and error is None else ""
    usage = AgentResponseUsage(
        input_tokens=(outcome.usage.get("prompt_tokens", 0) if outcome else 0),
        output_tokens=(outcome.usage.get("completion_tokens", 0) if outcome else 0),
        turns=outcome.turns if outcome else 0,
        tool_calls=outcome.tool_calls if outcome else 0,
    )
    status = "failed" if error is not None else "completed"
    await journal(
        session,
        record,
        f"response.{status}",
        {"response_id": response_id, "text": text[:2000], **({"error": error.model_dump()} if error else {})},
    )
    if error is not None and error.code == "budget_exceeded" and record.kind != "conversation":
        # The key is spent: nothing more can be said in this session. (A conversation's turn key ends with
        # its turn; the next turn is reserved from what is left of the conversation's cap.)
        await close_session(session, record, reason="budget_exceeded")
    await release_connection(session)
    booked = AgentResponse(
        id=response_id,
        session_id=record.id,
        status=status,
        output=[AgentOutputMessage(content=[AgentOutputText(text=text)])] if text else [],
        output_text=text,
        usage=usage,
        error=error,
    )
    booked.measured.update(outcome.usage if outcome else {})  # for the settlement (ADR 0289)
    return booked


def tool_parameters(tool: BrokerTool) -> dict[str, Any]:
    schema = tool.announcement(keep_confirm=True).get("inputSchema")
    return dict(schema) if isinstance(schema, dict) else {"type": "object", "properties": {}}


async def session_tools(
    session: AsyncSession, spec: AgentSpec, project: Project, person: frozenset[str] | None = None
) -> dict[str, BrokerTool]:
    """The read tools the agent's `mcp_servers` grant in the project: a write or an approval is a
    governed action, which needs a work item, so a session is not offered one. `person` is the groups of
    the session's user (ADR 0279): a connector restricted to groups is offered to a member only."""
    from .broker import profile_entries_of_spec, selection_of_spec, tools_of_selection

    stored = spec.model_dump(mode="json")
    granted = await tools_of_selection(
        session,
        selection_of_spec(stored),
        project,
        profiles=profile_entries_of_spec(stored),
        person=person,
    )
    return {name: tool for name, tool in granted.items() if not tool.is_write and not tool.needs_approval}


@dataclass(frozen=True, slots=True)
class SessionToolAnswer:
    """A session's tool call, answered (`AgentSessionToolAnswer`): the text the model reads, and what
    changes its meaning, as a run's call says it (`callRunTool`, #1349) — the status the call ended
    with (the server's, `400` for arguments the schema refuses, `429` past the cap, `451` for a result
    withheld), the calls the cap leaves the session (`None` without a cap), the injection guard's
    flags (`sandbox.prompt_injection` `warn` or `block`)."""

    text: str
    status_code: int = 200
    remaining: int | None = None
    suspicions: list[dict[str, Any]] = field(default_factory=list)

    def for_the_model(self) -> str:
        """The text with its notices, for a channel with no error flag (#1399), composed as a hosted
        session's runner composes its MCP result (`tranibor_core.tool_answer`)."""
        answer = {"status_code": self.status_code, "remaining": self.remaining, "suspicions": self.suspicions}
        return render_text(answer, self.text, "session")


async def call_session_tool(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    tool: BrokerTool,
    arguments: dict[str, Any],
    identities: Mapping[str, str] | None = None,
    turn_calls: int | None = None,
) -> str:
    """What a loop that gives its model text reads of `answer_session_tool` (a prompt session's tool
    message, a realtime session's `function_call_output`): the courtier's text between the same
    notices a hosted session's runner says (#1399) — the injection guard's flags first, the calls the
    cap leaves the session last — and, since neither channel has an error flag, a status of 400 or
    more said first (`tranibor_core.tool_answer.render_text`)."""
    return (
        await answer_session_tool(session, record, project, tool, arguments, identities, turn_calls)
    ).for_the_model()


async def answer_session_tool(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    tool: BrokerTool,
    arguments: dict[str, Any],
    identities: Mapping[str, str] | None = None,
    turn_calls: int | None = None,
    still_speaks: Callable[[AsyncSession], Awaitable[None]] | None = None,
) -> SessionToolAnswer:
    """One read through the courtier, as a run's. `still_speaks` (S89-35): a turn token's lease, checked
    again after the connector returned and before anything is booked; it raises when the turn is over.
    What the call holds: the policy's cap (counted on the turn when `turn_calls` says how many calls the
    turn made before this one, on the session's running total otherwise), the
    schema, the connector's key resolved here (or, in `identities`, the person's exchanged token, ADR
    0135: the mode the agent version picks per connector, `service` for any it does not list), the
    injection guard, a ledger line. What the model reads back is text: the text blocks and, when they do
    not serialize it, the `structuredContent` (S40-18c), guarded as read."""
    from tranibor_core.policy import PolicyEngine

    from .broker import ArgumentsRefused, call, check_arguments
    from .conversation_booking import calls_left, ceiling_reached
    from .definitions import effective_policy

    engine = PolicyEngine(await effective_policy(session, project.id))
    cap = engine.max_tool_calls_per_run()
    if (refused := ceiling_reached(record, cap, turn_calls)) is not None:
        return SessionToolAnswer(refused, 429, 0)
    try:
        check_arguments(tool, arguments)
    except ArgumentsRefused as refusal:
        return SessionToolAnswer(str(refusal), 400, calls_left(cap, record, turn_calls))
    if (why := tool.approval_for(arguments)) is not None:
        # No person can be asked here (ADR 0250 §7): the matching call is refused, never proposed.
        return SessionToolAnswer(
            f"approval_required: a person must approve this call ({why['level']}'s approval condition matched"
            f" at {why['path']}); it cannot be made from here: a person makes it through a workflow",
            403,
            calls_left(cap, record, turn_calls),
        )
    # The server is called with no connection of the request held when its owner allowed it
    # (`allow_release_during_calls`, #1376): the broker commits first. What follows is the call's
    # booking — the count, its line, its events with their notification —, one transaction after the
    # call, committed here in the scope the call left with; all of it is kept or none.
    acting = await _acting(session, record, tool, identities)
    code, body = await call(session, tool, arguments, project=project, acting=acting)
    provider = f"mcp:{tool.connector.name}"
    if still_speaks is not None:
        try:
            await still_speaks(session)
        except Exception:
            log.warning("tool_call.not_booked", session_id=record.id, tool=tool.name, error="lease_lost")
            raise
    try:
        answer = await _book_the_tool_call(
            session, record, project, tool, engine, cap, code, body, acting, turn_calls
        )
        if answer.status_code < 400:
            from .conversation_interfaces import SHOWN, note

            # ADR 0353: what its server shows of this call, beside the answer.
            if await note(session, record, tool, arguments) is not None:
                answer = replace(answer, text=f"{answer.text}\n\n{SHOWN}")
        if release_allowed(session):
            await release_connection(session)
        if tool.operation.name == "web_fetch" and answer.status_code < 400 and arguments.get("url"):
            # S63-52: a page the turn read is a numbered source and counts as a page read.
            from .conversation_steps import number_web_page

            answer = replace(answer, text=number_web_page(str(arguments["url"]), answer.text))
    except Exception as failure:
        # The call was made and is not booked: said here, with what its line would have held,
        # besides the error its caller gets.
        log.warning(
            "tool_call.not_booked",
            session_id=record.id,
            project=project.slug,
            tool=tool.name,
            provider=provider,
            status_code=code,
            cost_usd=tool.operation.price_usd or 0.0,
            error=type(failure).__name__,
        )
        raise
    return answer


async def _acting(
    session: AsyncSession, record: AgentSessionRecord, tool: BrokerTool, identities: Mapping[str, str] | None
) -> Acting:
    """Who this call is for: the person of the conversation when the agent version picks `user_exchange`
    for the connector, the connector's own identity otherwise (ADR 0135)."""
    mode = (identities or {}).get(tool.connector.name)
    if mode not in (USER_EXCHANGE, USER_CONSENT):
        # The connector's own identity, for the person who is talking: a server that asks each member for a
        # secret of their own (ADR 0278) receives that person's, beside the organisation's.
        return Acting(SERVICE, org_id=record.org_id, person=record.user_id or "")
    user = await session.get(User, record.user_id) if record.user_id else None
    return Acting(
        USER_CONSENT if mode == USER_CONSENT else USER_EXCHANGE,
        user_id=record.user_id or "",
        subject=(user.oidc_sub if user is not None else None) or record.user_id or "",
        org_id=record.org_id,
        actor=f"assistant:{record.agent_slug}",
    )


async def _book_the_tool_call(  # noqa: PLR0913 - one call, fact by fact
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    tool: BrokerTool,
    engine: PolicyEngine,
    cap: int,
    code: int,
    body: Any,
    acting: Acting | None = None,
    turn_calls: int | None = None,
) -> SessionToolAnswer:
    """What the model reads back from a session's tool call, guarded, and what changes its meaning: the
    connector's side of it (the text of the result, the missing account); the booking itself is
    `conversation_booking.book_call`, the same for every tool of a conversation."""
    from .broker import member_audit, session_text
    from .conversation_booking import book_call, calls_left, refused_by_network

    text = session_text(body) if code < 400 else json.dumps(body, default=str)[:2000]
    booked = await book_call(
        session,
        record,
        tool=tool.name,
        provider=f"mcp:{tool.connector.name}",
        need=None,
        status=code,
        text=text,
        body=body,
        price_usd=tool.operation.price_usd or 0.0,
        project=project,
        mode=engine.policy.sandbox.prompt_injection,
        connector=tool.connector.name,
        operation=tool.operation.name,
        audit={**(acting or Acting(SERVICE)).audit(tool.connector.name), **member_audit()},
    )
    if code == 422 and isinstance(body, dict) and body.get("connect_url"):
        # What the MCP door reports as `missing_accounts`: the need, and where the person connects it.
        from .connected_accounts import NOT_CONNECTED
        from .conversation_signals import note_missing_account

        if body.get("type") == NOT_CONNECTED:
            await note_missing_account(session, record, tool.name.split("__", 1)[0], str(body["connect_url"]))
    # The calls the cap leaves, on the turn when it is counted, on the running total otherwise.
    in_turn = None if turn_calls is None else turn_calls + (0 if refused_by_network(body) else 1)
    return SessionToolAnswer(booked.text, booked.status, calls_left(cap, record, in_turn), booked.suspicions)


# ───────────────────────────── closing ─────────────────────────────


async def close_session(session: AsyncSession, record: AgentSessionRecord, *, reason: str = "closed") -> None:
    """Books the key's spend with `session_id`, revokes the key, forgets its secret. Idempotent."""
    if record.status != "open":
        return
    from .costs import record_cost, subject_project_of
    from .model_catalogue import priced_spend

    gateway = await session_gateway(session, record.org_id, record.model, settling=True)
    settings = get_settings()
    key_row = None
    priced: dict[str, Any] = {}
    if record.gateway_key_id:
        key_row = (
            await session.execute(select(GatewayKeyRow).where(GatewayKeyRow.key_id == record.gateway_key_id))
        ).scalar_one_or_none()
        spend = await gateway.spend(record.gateway_key_id)
        relayed = await _relayed(session, record)
        if relayed is not None:
            # A voice session books what its relay measured (S41-15); the gateway's count is kept
            # beside it, never booked.
            priced = {"priced_by": "relay", "gateway_cost_usd": spend.cost_usd}
            spend = relayed
        else:
            spend, priced = await priced_spend(
                session,
                record.org_id,
                [record.model, *spend.models_used],
                spend,
                measured="spend_readback" in getattr(gateway, "capabilities", {"spend_readback"}),
            )
        entry = await record_cost(
            session,
            project_id=record.project_id,
            work_item_id=None,
            run_id=None,
            provider=spend.models_used[0].split("/")[0] if spend.models_used else "",
            model=record.model,
            backend="prompt",
            stage_role=None,
            size=None,
            tokens_in=spend.tokens_in,
            tokens_out=spend.tokens_out,
            tokens_cached=spend.tokens_cached,
            tokens_cache_write=spend.tokens_cache_write,
            tokens_cache_write_1h=spend.tokens_cache_write_1h,
            cost_usd=spend.cost_usd,
            fx_rate=settings.fx_usd_eur,
        )
        entry.session_id = record.id
        entry.agent_slug, entry.agent_version = record.agent_slug, record.agent_version
        entry.subject_project_id = await subject_project_of(session, record)  # ADR 0348 §11
        record.cost_usd = round(record.cost_usd + spend.cost_usd, 6)
        try:
            await gateway.revoke(record.gateway_key_id)
            revoked = True
        except Exception as error:  # a cleanup: the key still dies at its TTL
            log.warning("agent_session.key_not_revoked", session_id=record.id, error=str(error)[:300])
            revoked = False
        if key_row is not None:
            key_row.revoked = revoked
            key_row.spend_usd = spend.cost_usd
    await get_secret_store().delete(session, record.org_id, secret_name(record.id))
    if record.pod is not None:
        from .agent_hosted_sessions import stop_pod

        await stop_pod(record, reason)
    record.status = "closed" if reason in _CLEAN_ENDS else "failed"
    record.reason = reason
    record.closed_at = utcnow()
    closed = {"reason": reason, "cost_usd": record.cost_usd}
    if priced.get("priced_by") == "relay":
        closed.update(priced)
    await journal(session, record, "session.closed", closed)
    log.info("agent_session.closed", session_id=record.id, reason=reason, cost_usd=record.cost_usd)


async def opened_terms(session: AsyncSession, record: AgentSessionRecord) -> dict[str, Any]:
    """What `session.opened` journaled: the reservation and, for a voice session, its prices."""
    payload = (
        (
            await session.execute(
                select(AgentSessionEvent.payload)
                .where(AgentSessionEvent.session_id == record.id, AgentSessionEvent.type == "session.opened")
                .order_by(AgentSessionEvent.seq)
            )
        )
        .scalars()
        .first()
    )
    return dict(payload or {})


async def _relayed(session: AsyncSession, record: AgentSessionRecord) -> Spend | None:
    """What a voice session's relay priced, summed from its journal: what a relay that died left
    there is booked by the sweep the same way."""
    from .realtime_spend import relayed_spend

    payloads = (
        await session.execute(
            select(AgentSessionEvent.payload).where(
                AgentSessionEvent.session_id == record.id, AgentSessionEvent.type == "response.done"
            )
        )
    ).scalars()
    return relayed_spend(list(payloads), record.model)


async def sweep_expired(session: AsyncSession, project_id: str) -> int:
    """Closes the project's sessions past their expiry: their spend is booked, their keys revoked."""
    rows = (
        await session.execute(
            select(AgentSessionRecord).where(
                AgentSessionRecord.project_id == project_id,
                AgentSessionRecord.kind == "session",
                AgentSessionRecord.status == "open",
                AgentSessionRecord.expires_at <= utcnow(),
            )
        )
    ).scalars()
    closed = 0
    for row in list(rows):
        await close_session(session, row, reason="expired")
        closed += 1
    return closed


# ───────────────────────────── the journal ─────────────────────────────


async def _append(
    session: AsyncSession, record: AgentSessionRecord, type_: str, payload: dict[str, Any]
) -> None:
    last = (
        await session.execute(
            select(func.coalesce(func.max(AgentSessionEvent.seq), 0)).where(
                AgentSessionEvent.session_id == record.id
            )
        )
    ).scalar_one()
    session.add(
        AgentSessionEvent(
            org_id=record.org_id,
            session_id=record.id,
            seq=int(last) + 1,
            type=type_,
            payload=payload,
            ts=utcnow(),
        )
    )
    await session.flush()


async def _take_the_transcript(session: AsyncSession, record: AgentSessionRecord) -> None:
    """A turn served by a runner is written by several requests at once (a tool's steps while the answer's
    words come in, two calls together): each takes the conversation's row until it commits, so no two read the
    same last number. An UPDATE that changes nothing, since SQLite has no `FOR UPDATE`."""
    row = AgentSessionRecord
    await session.execute(
        update(row)
        .where(row.id == record.id)
        .values(turn_calls_served=row.turn_calls_served)
        .execution_options(synchronize_session=False)
    )


async def journal(
    session: AsyncSession, record: AgentSessionRecord, type_: str, payload: dict[str, Any]
) -> None:
    """One event of the transcript, numbered in order: text only, never audio."""
    from .runner_turns import by_a_runner

    if by_a_runner(record):
        await _take_the_transcript(session, record)
    await _append(session, record, type_, payload)
    if type_ == "action.proposed":  # every proposal, whichever tool made it, is shown (S63-52)
        from .action_preview import summary_phrase_of

        proposed = await session.get(ConversationAction, str(payload.get("action_id") or ""))
        note_proposal(
            str(payload.get("action_id") or ""),
            str(payload.get("summary") or ""),
            summary_phrase_of(proposed) if proposed is not None else None,
        )


async def _calls_so_far(session: AsyncSession, record: AgentSessionRecord) -> int:
    """The ordinal of the session's last measured call: a response's last call is always kept."""
    last = (
        await session.execute(
            select(AgentSessionEvent.payload)
            .where(AgentSessionEvent.session_id == record.id, AgentSessionEvent.type == CONTEXT_BREAKDOWN)
            .order_by(AgentSessionEvent.seq.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    call = (last or {}).get("call")
    return call if isinstance(call, int) else 0


async def session_dto(session: AsyncSession, record: AgentSessionRecord, project_slug: str) -> AgentSession:
    events = (
        await session.execute(
            select(AgentSessionEvent)
            .where(AgentSessionEvent.session_id == record.id)
            .order_by(AgentSessionEvent.seq)
        )
    ).scalars()
    return AgentSession(
        id=record.id,
        agent=record.agent_slug,
        agent_version=record.agent_version,
        project=project_slug,
        status=record.status,
        reason=record.reason,
        model=record.model,
        responses=record.responses,
        tool_calls=record.tool_calls,
        cost_usd=record.cost_usd,
        created_at=record.created_at,
        expires_at=record.expires_at,
        closed_at=record.closed_at,
        events=[
            AgentSessionEventDto(seq=e.seq, type=e.type, ts=e.ts, payload=e.payload or {}) for e in events
        ],
    )


__all__ = [
    "DEFAULT_SESSION_USD",
    "SESSION_TTL_S",
    "SessionToolAnswer",
    "answer_session_tool",
    "budget_refusal",
    "call_session_tool",
    "close_session",
    "journal",
    "mint_key",
    "open_session",
    "reserve_budget",
    "respond",
    "secret_name",
    "session_dto",
    "session_gateway",
    "session_tools",
    "set_model_transport",
    "set_session_gateway",
    "sweep_expired",
    "tool_parameters",
]
