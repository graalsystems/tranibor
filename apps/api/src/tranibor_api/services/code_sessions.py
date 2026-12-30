# SPDX-License-Identifier: Apache-2.0
"""A person's coding CLI on a project, through the platform (ADR 0344, S104-02): a code session.

A session opens from a person's own session (never an API token), on a project where they hold `item:control`,
under the organisation's setting `code_sessions` and the deployment's `TRANIBOR_CODE_SESSIONS`. It has one
credential: the organisation's gateway key (minted for the session, capped by the smallest of the
organisation's `code_session_budget_usd` and what is left of the project's day and the organisation's month,
alive for `code_session_max_hours` at most), or the person's own lent account, where `code_session_credential`
(`tranibor_core.placement`) says it serves: then no key is minted and no token is sent anywhere. Either way it
mints an MCP token bound to the project, the person's own rights, expiring with the session.

On a work item it **holds** the item: paused for the session, refused while a run is in flight or another
session holds it. It ends by its person (`close`, with what the person made and what becomes of the item), by
an administrator or a project maintainer (`revoke`), or when it stops beating (`expire_due`, the sweep's own
function: S104-06 schedules it). Every end revokes the key and the token, books the spend (a hook of
S104-06's), and leaves the item released, paused unless its person chose otherwise.

A session holds no content: no prompt, no answer, no file, no diff (ADR 0344 §12). The key and the token
are in
the answer that opens it and nowhere else: the row keeps their ids.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ProjectConfig, TraniborEvent
from tranibor_contracts.enums import EventType, RunStatus
from tranibor_core import ModelResolutionError, ModelResolver, utcnow
from tranibor_core.code_sessions_setting import (
    code_session_budget_usd_of,
    code_session_max_hours_of,
    code_sessions_enabled_of,
)
from tranibor_core.domain import Spend
from tranibor_core.domain import aware as _aware_or_none
from tranibor_core.lent_choice import LentAccounts
from tranibor_core.permissions import model_refusal
from tranibor_core.placement import RunFacts, code_session_credential
from tranibor_core.policy_ceiling import guards_model_calls, requires_guarded_calls
from tranibor_core.project_subscriptions_switch import org_project_subscriptions

from ..audit import record
from ..config import get_settings
from ..db.base import uuid7
from ..db.models import (
    ApiToken,
    CodeSession,
    GatewayKeyRow,
    Organization,
    Project,
    Run,
    User,
    WorkItem,
)
from ..decision_session import holds_a_person_session
from ..errors import ApiError, forbidden, not_found
from ..events import broadcast
from ..keyset import keyset_page
from ..logging import get_logger
from ..object_store import object_store
from ..rbac import Permission, Principal
from ..schemas.code_sessions import (
    CodeSessionAccess,
    CodeSessionBeat,
    CodeSessionClose,
    CodeSessionClosed,
    CodeSessionDto,
    CodeSessionOpen,
    CodeSessionOpened,
    CodeSessionPage,
    CodeSessionTokens,
)
from ..security import generate_api_token
from ..tenant_host import org_base_url
from . import lent_subscriptions
from .agent_sessions import session_gateway
from .confidential import hidden_from, unfiltered
from .events import persist_event
from .spaces import capabilities
from .usage_activity import CODE_SESSION, record_activity
from .work_item_controls import apply_control, rerun_stage
from .work_item_handoff import handoff_of as work_item_handoff_of

if TYPE_CHECKING:
    from tranibor_adapters.base import GatewayAdapter

log = get_logger(__name__)

#: How often the CLI beats (`CodeSessionAccess.heartbeat_seconds`), and how long without one ends a session.
HEARTBEAT_SECONDS: Final = 300
NO_HEARTBEAT_SECONDS: Final = 20 * 60
#: The `gateway_keys.run_id` of a session's key: `code:<session id>`, counted by `open_reservations`
#: while it lives.
KEY_PREFIX: Final = "code:"
#: The event a work item's timeline reads a session's opening and closing from.
CODE_SESSION_EVENT: Final = EventType.WORKITEM_CODE_SESSION.value
#: The scope of the MCP token a session mints (ADR 0344 §7): the door's writes, the person's own rights.
MCP_SCOPES: Final = ["mcp:write"]
#: The default model of a tool: the organisation's `standard` tier, as an agent's default is.
DEFAULT_PROFILE: Final = "profile:standard"

#: The problem codes of the stream (the contract's).
CODE_SESSIONS_OFF: Final = "code_sessions_off"
REQUIRES_SESSION: Final = "code_session_requires_session"
PLACE_NOT_OFFERED: Final = "place_not_offered"
MODEL_NOT_ALLOWED: Final = "model_not_allowed"
MODEL_DOOR_NOT_CONFIGURED: Final = "model_door_not_configured"
BUDGET_SPENT: Final = "budget_spent"
WORK_ITEM_CLOSED: Final = "work_item_closed"
WORK_ITEM_RUN_IN_FLIGHT: Final = "work_item_run_in_flight"
WORK_ITEM_HELD: Final = "work_item_held"
THEN_REQUIRED: Final = "then_required"
DECLARED_TOKENS_NOT_ALLOWED: Final = "declared_tokens_not_allowed"
THEN_WITHOUT_WORK_ITEM: Final = "then_without_work_item"
NOT_OPEN: Final = "code_session_not_open"


def problem(status: int, title: str, code: str, detail: str) -> ApiError:
    """A refusal that carries its `code` as a member of the problem document, as the contract declares it."""
    return ApiError(status, title, detail, extra={"code": code})


# ───────────────────────────── the deployment's switch ─────────────────────────────


def _aware(value: datetime) -> datetime:
    """`value` with its zone (SQLite hands back naive instants)."""
    found = _aware_or_none(value)
    assert found is not None
    return found


def served() -> bool:
    """Whether this deployment serves code sessions (`TRANIBOR_CODE_SESSIONS`)."""
    return bool(get_settings().code_sessions)


def require_served() -> None:
    """404 where the operator did not turn it on: the routes are not there."""
    if not served():
        raise ApiError(
            404,
            "Not Found",
            "code sessions are not served on this deployment (`TRANIBOR_CODE_SESSIONS`)",
        )


def member_of(principal: Principal, org: str) -> bool:
    """A role on the organisation, or on one of its projects."""
    return org in principal.org_roles or any(key.startswith(f"{org}/") for key in principal.project_roles)


# ───────────────────────────── what the rows say ─────────────────────────────


def _no_change(row: CodeSession) -> bool:
    """A closed session that spent and declared no commit: a signal for the people who govern the project,
    never a verdict (ADR 0344 §9)."""
    return row.status == "closed" and (row.spent_usd or 0.0) > 0 and row.revisions == 0


async def dtos(session: AsyncSession, rows: Sequence[CodeSession]) -> list[CodeSessionDto]:
    """The rows as the contract's DTO, the names read in one query each."""
    if not rows:
        return []
    projects = {
        p.id: p
        for p in (await session.execute(select(Project).where(Project.id.in_({r.project_id for r in rows}))))
        .scalars()
        .all()
    }
    orgs = {
        o.id: o.slug
        for o in (
            await session.execute(select(Organization).where(Organization.id.in_({r.org_id for r in rows})))
        )
        .scalars()
        .all()
    }
    users = {
        u.id: u
        for u in (await session.execute(select(User).where(User.id.in_({r.user_id for r in rows}))))
        .scalars()
        .all()
    }
    wanted = {r.work_item_id for r in rows if r.work_item_id}
    keys = (
        dict(
            (
                await session.execute(
                    select(WorkItem.id, WorkItem.tracker_key).where(WorkItem.id.in_(wanted))
                )
            ).all()
        )
        if wanted
        else {}
    )
    return [
        CodeSessionDto(
            id=row.id,
            org=orgs.get(row.org_id, ""),
            project=projects[row.project_id].slug,
            project_id=row.project_id,
            work_item_id=row.work_item_id,
            work_item_key=keys.get(row.work_item_id or ""),
            user_id=row.user_id,
            user_display=(users[row.user_id].display_name or users[row.user_id].email)
            if row.user_id in users
            else None,
            tool=row.tool,
            place=row.place,
            credential=row.credential,
            provider=row.provider,
            model=row.model,
            status=row.status,
            reason=row.reason,
            budget_usd=row.budget_usd,
            spent_usd=row.spent_usd,
            tokens=CodeSessionTokens(**row.tokens) if row.tokens else None,
            tokens_declared=bool(row.tokens) and row.credential == "subscription",
            opened_at=row.opened_at,
            expires_at=row.expires_at,
            last_seen_at=row.last_seen_at,
            closed_at=row.closed_at,
            workspace_url=row.workspace_url,
            final_head=row.final_head,
            revisions=row.revisions,
            files_changed=row.files_changed,
            pushed=row.pushed,
            then=row.then_choice,
            no_change=_no_change(row),
            revoked_by=row.revoked_by,
            revoke_reason=row.revoke_reason,
        )
        for row in rows
    ]


async def one_dto(session: AsyncSession, row: CodeSession) -> CodeSessionDto:
    return (await dtos(session, [row]))[0]


async def _project_of(session: AsyncSession, row: CodeSession) -> tuple[Project, str]:
    project = await session.get(Project, row.project_id)
    organisation = await session.get(Organization, row.org_id)
    assert project is not None and organisation is not None  # the foreign keys cascade
    return project, organisation.slug


# ───────────────────────────── the spend ─────────────────────────────

#: How long a read of a key's spend serves a beat (the CLI beats every five minutes, Activity reads the row).
LIVE_SPEND_TTL_S: Final = 60.0
#: The read-back of a key that spent but whose spend the gateway has not written yet (LiteLLM batches its
#: spend logs, ADR 0289): read again every step until it shows, or the timeout is out.
READBACK_STEP_S: Final = 1.5
READBACK_TIMEOUT_S: Final = 20.0
#: A session open at least this long had its tool running: its spend is waited for at the end even when no
#: beat saw it (a session shorter than a beat, 14 s of opencode on 2026-12-22, booked nothing while LiteLLM
#: held 0.12 USD under its key). One opened and closed at once (a worktree refused) is read once.
RAN_AFTER_S: Final = 5.0
#: The last read of a session's spend by a beat: `(monotonic time, spend or None)`, per session.
_LIVE: dict[str, tuple[float, Spend | None]] = {}


def _measured(gateway: Any) -> bool:
    return "spend_readback" in getattr(gateway, "capabilities", {"spend_readback"})


async def _read_back(gateway: Any, key_id: str, *, expects: bool) -> Spend:
    """The spend of the session's key, once the gateway has written it (ADR 0289): a session a beat saw
    spend on is read again until tokens show, as a run's key is (`outcome._read_back`, which the API may not
    import: a session has no runner to count turns, so the beat's own reading is the evidence)."""
    spend: Spend = await gateway.spend(key_id)
    deadline = time.monotonic() + READBACK_TIMEOUT_S
    while expects and not (spend.tokens_in or spend.tokens_out) and time.monotonic() < deadline:
        await asyncio.sleep(min(READBACK_STEP_S, max(deadline - time.monotonic(), 0.0)))
        spend = await gateway.spend(key_id)
    return spend


def _ran(row: CodeSession) -> bool:
    """Whether the session lasted long enough for its tool to have called the gateway (`RAN_AFTER_S`)."""
    opened = row.opened_at if row.opened_at.tzinfo else row.opened_at.replace(tzinfo=UTC)
    return (utcnow() - opened).total_seconds() >= RAN_AFTER_S


async def book_code_session_spend(session: AsyncSession, row: CodeSession) -> None:
    """Read the session's key spend back from the gateway and book it in the ledger, once (`spend_collected`).

    Every end of a session calls it, before the key is revoked, so that this is the one place a session's
    spend is booked. One ledger line `kind="model"`, `backend` the tool, `code_session_id` and `user_id`,
    priced as a run is (the organisation's price override replaces the gateway's figure). A session on the
    person's own account has no key and nothing the organisation spent: no line, `spent_usd` stays unknown."""
    _LIVE.pop(row.id, None)
    if row.spend_collected:
        return
    row.spend_collected = True
    if not row.gateway_key_id:
        return
    from .costs import record_cost
    from .model_catalogue import priced_spend

    gateway = await session_gateway(session, row.org_id, row.model, settling=True)
    measured = _measured(gateway)
    spend = await _read_back(gateway, row.gateway_key_id, expects=bool(row.spent_usd) or _ran(row))
    spend, _priced = await priced_spend(
        session, row.org_id, [row.model or "", *spend.models_used], spend, measured=measured
    )
    entry = await record_cost(
        session,
        project_id=row.project_id,
        work_item_id=row.work_item_id,
        run_id=None,
        provider=spend.models_used[0].split("/")[0] if spend.models_used else "",
        model=row.model or "",
        backend=row.tool,
        stage_role=None,
        size=None,
        tokens_in=spend.tokens_in,
        tokens_out=spend.tokens_out,
        tokens_cached=spend.tokens_cached,
        tokens_cache_write=spend.tokens_cache_write,
        tokens_cache_write_1h=spend.tokens_cache_write_1h,
        cost_usd=spend.cost_usd,
        fx_rate=get_settings().fx_usd_eur,
    )
    entry.code_session_id = row.id
    entry.user_id = row.user_id
    row.spent_usd = round(spend.cost_usd, 6)
    row.tokens = _tokens_of(spend)


def _tokens_of(spend: Spend) -> dict[str, int]:
    return {
        "input": spend.tokens_in,
        "output": spend.tokens_out,
        "cache_read": spend.tokens_cached,
        "cache_write": spend.tokens_cache_write,
    }


async def live_spend(session: AsyncSession, row: CodeSession) -> Spend | None:
    """What the session's key has spent so far, as the gateway says, read at most once a minute; none for a
    session without a key, or when the gateway does not answer. It also writes it on the row, so that the
    session's page and Activity show it live."""
    if row.status != "open" or not row.gateway_key_id:
        return None
    seen = _LIVE.get(row.id)
    if seen is not None and time.monotonic() - seen[0] < LIVE_SPEND_TTL_S:
        return seen[1]
    try:
        gateway = await session_gateway(session, row.org_id, row.model, settling=True)
        read: Spend | None = await gateway.spend(row.gateway_key_id)
    except Exception as error:  # a reading: the beat still answers
        log.warning("code_session.spend_unread", session_id=row.id, error=str(error)[:300])
        read = None
    _LIVE[row.id] = (time.monotonic(), read)
    if read is not None and (read.tokens_in or read.tokens_out):
        row.spent_usd, row.tokens = round(read.cost_usd, 6), _tokens_of(read)
    return read


async def _cap_reached(session: AsyncSession, row: CodeSession) -> bool:
    spend = await live_spend(session, row)
    return bool(
        spend is not None and row.budget_usd and row.budget_usd > 0 and spend.cost_usd >= row.budget_usd
    )


# ───────────────────────────── opening ─────────────────────────────


async def _project(
    session: AsyncSession, principal: Principal, organisation: Organization, slug: str
) -> Project:
    """The project, where the person may control its work: unknown or unseen is a 404, seen without
    `item:control` a 403, as for any control of its work items."""
    project = (
        await session.execute(select(Project).where(Project.org_id == organisation.id, Project.slug == slug))
    ).scalar_one_or_none()
    if project is None or principal.role_for(organisation.slug, project.slug) is None:
        raise not_found("Project", slug)
    if not principal.can(Permission.ITEM_CONTROL, organisation.slug, project.slug):
        raise forbidden("opening a code session needs at least the developer role on the project")
    return project


async def _item(session: AsyncSession, project: Project, ident: str) -> WorkItem:
    item = (
        await session.execute(
            select(WorkItem).where(
                WorkItem.project_id == project.id, or_(WorkItem.id == ident, WorkItem.tracker_key == ident)
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise not_found("Work item", ident)
    return item


async def _check_item(session: AsyncSession, item: WorkItem) -> None:
    """The refusals of ADR 0344 §8: a closed item, a run in flight, another session's hold."""
    if item.closed_at is not None:
        raise problem(
            409,
            "Work item closed",
            WORK_ITEM_CLOSED,
            f"`{item.tracker_key}` is closed: a code session takes over an open work item",
        )
    running = (
        await session.execute(
            select(Run.id)
            .where(
                Run.work_item_id == item.id,
                Run.status.in_([RunStatus.QUEUED.value, RunStatus.RUNNING.value]),
            )
            .limit(1)
        )
    ).first()
    if running is not None:
        raise problem(
            409,
            "Run in flight",
            WORK_ITEM_RUN_IN_FLIGHT,
            f"a run of `{item.tracker_key}` is queued or running: stop it first, with a reason",
        )
    await expire_due(session, work_item_id=item.id)  # a hold nobody beats for is not a hold
    holder = (
        await session.execute(
            select(CodeSession.id)
            .where(CodeSession.work_item_id == item.id, CodeSession.status == "open")
            .limit(1)
        )
    ).first()
    if holder is not None:
        raise problem(
            409, "Work item held", WORK_ITEM_HELD, f"`{item.tracker_key}` is held by another code session"
        )


async def _credential(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    project: Project,
    body: CodeSessionOpen,
) -> tuple[str, str | None]:
    """(`gateway` or `subscription`, the provider) of the session, by the owner's rule (ADR 0344 §3)."""
    from .definitions import ceiling_of, effective_policy

    policy = await effective_policy(session, project.id)
    facts = RunFacts(
        backend="claude-code",
        llm_guard=bool(policy.sandbox.llm_security_analyzer),
        guarded_calls=guards_model_calls(policy),
        guard_required=requires_guarded_calls(ceiling_of(organisation)),
    )
    decided = code_session_credential(
        tool=body.tool,
        asked=body.credential,
        person=principal.user_id,
        person_name=principal.display_name or principal.email,
        facts=facts,
        shared=capabilities(project).members,
        project_subscriptions=org_project_subscriptions(organisation.settings),
        lent=LentAccounts(
            await lent_subscriptions.lent_choices(session, organisation.id, principal.user_id), project.id
        ),
    )
    if decided.credential is None:
        code = decided.obstacles[0][0]
        said = "; ".join(f"`{c}`: {w}" for c, w in decided.obstacles)
        raise problem(
            422, "Own account not usable", code, f"your own account does not serve this session: {said}"
        )
    return decided.credential, decided.provider


async def _model(
    session: AsyncSession, organisation: Organization, project: Project, tool: str, asked: str | None
) -> tuple[str, GatewayAdapter]:
    """The one model the session's key serves, and the gateway that serves it: the organisation's default for
    the tool, or the one the person names when the organisation allows it (the catalogue, the project's
    policy and its permission rules, as an agent's model is)."""
    from tranibor_contracts import ModelProfile

    from .data_class_check import data_class_refusal
    from .data_reach import project_reach
    from .gateway import org_brings_its_gateway, org_gateway_url
    from .model_catalogue import load_policy
    from .permission_rules import levels_for

    gateway = await session_gateway(session, organisation.id)
    resolver = ModelResolver(
        gateway_url=await org_gateway_url(session, organisation.id) or get_settings().gateway_url,
        gateway_models=await gateway.list_models(),
        catalogue=await load_policy(session, organisation.id, project=project.slug),
        gateway_carries_routes=not await org_brings_its_gateway(session, organisation.id),
    )
    config = ProjectConfig.model_validate(project.config or {})
    requested = asked or DEFAULT_PROFILE
    if asked and "/" not in asked and not asked.startswith("profile:"):
        # An alias without a slash goes through a profile of its own, never an organisation tier of that name.
        models = config.models.model_copy(
            update={"profiles": {**config.models.profiles, "code-session": ModelProfile(litellm_model=asked)}}
        )
        requested, config = "profile:code-session", config.model_copy(update={"models": models})
    try:
        resolved = resolver.resolve(requested, project=config, backend=tool)
    except ModelResolutionError as refusal:
        raise problem(422, "Model not allowed", MODEL_NOT_ALLOWED, str(refusal)) from refusal
    refused = model_refusal(await levels_for(session, project, None), resolved.litellm_model)
    if refused is not None:
        raise problem(422, "Model not allowed", MODEL_NOT_ALLOWED, refused)
    # And to the data the session can reach (ADR 0351): a session has no agent, so the project's own class.
    if (
        by_data := await data_class_refusal(
            session,
            organisation,
            model_name=resolved.litellm_model,
            provider_model=resolved.provider_model,
            reach=project_reach(organisation, project),
            where={
                "site": "code_session.open",
                "project": project.slug,
                "project_id": project.id,
                "subject": project.slug,
                "tool": tool,
            },
        )
    ) is not None:
        raise problem(422, "Model not allowed", MODEL_NOT_ALLOWED, by_data)
    return resolved.litellm_model, await session_gateway(session, organisation.id, resolved.litellm_model)


async def _reserve(session: AsyncSession, organisation: Organization, project: Project) -> Any:
    """The smallest of the organisation's session cap and what is left of the project's day and the
    organisation's month (ADR 0047), the scopes locked as a run's reservation does."""
    from tranibor_core.policy import PolicyEngine

    from .budgets import (
        lock_budget_scopes,
        open_reservations,
        org_spent_since,
        project_spent_since,
        reserve,
        start_of_day,
        start_of_month,
    )
    from .definitions import ceiling_of, effective_policy

    engine = PolicyEngine(await effective_policy(session, project.id))
    ceiling = ceiling_of(organisation)
    org_cap = ceiling.budgets.monthly_org_usd if ceiling is not None else None
    scopes = []
    if engine.daily_budget() is not None:
        scopes.append(f"project:{project.id}")
    if org_cap is not None:
        scopes.append(f"org:{organisation.id}")
    await lock_budget_scopes(session, scopes)
    left: dict[str, float | None] = {"session": code_session_budget_usd_of(organisation.settings)}
    async with unfiltered(session):  # a cap counts every spend, a confidential project's too
        if (day := engine.daily_budget()) is not None:
            left["project_day"] = (
                day
                - await project_spent_since(session, project.id, start_of_day())
                - await open_reservations(session, project_id=project.id)
            )
        if org_cap is not None:
            left["org_month"] = (
                org_cap
                - await org_spent_since(session, organisation.id, start_of_month())
                - await open_reservations(session, org_id=organisation.id)
            )
    return reserve(left)


async def _mint_key(
    session: AsyncSession,
    gateway: GatewayAdapter,
    row: CodeSession,
    project: Project,
    item: WorkItem | None,
    *,
    budget_usd: float,
    ttl_s: int,
) -> Any:
    """A gateway key for the session's one model at `budget_usd`, as an agent session's key is minted: the
    project's team, the guard's marks, and its `gateway_keys` row named `code:<id>`."""
    from tranibor_adapters.base import llm_guard_plan
    from tranibor_core.content_guard import pii_metadata
    from tranibor_core.llm_guardrail import GUARD_METADATA_KEY, GUARD_REDACT, PII_METADATA_KEY
    from tranibor_core.policy import PolicyEngine

    from .agent_sessions import project_team
    from .definitions import effective_policy

    policy = await effective_policy(session, project.id)
    team_id = None
    if (daily := PolicyEngine(policy).daily_budget()) is not None:
        team_id = await gateway.ensure_team(project_team(project.id), daily)
    metadata: dict[str, Any] = {
        "project": project.slug,
        "work_item": item.tracker_key if item is not None else None,
        "code_session": row.id,
        "user": row.user_id,
        "tool": row.tool,
    }
    mask, unguarded = llm_guard_plan(policy.sandbox, gateway)
    if mask:
        if unguarded is not None:
            raise problem(422, "Unprocessable", MODEL_NOT_ALLOWED, unguarded)
        metadata[GUARD_METADATA_KEY] = GUARD_REDACT
    if policy.content is not None and (pii := pii_metadata(policy.content)):
        metadata[PII_METADATA_KEY] = pii
    key = await gateway.mint_key(
        metadata, budget_usd=budget_usd, ttl_s=ttl_s, models=[str(row.model)], team_id=team_id
    )
    session.add(
        GatewayKeyRow(
            key_id=key.key_id,
            run_id=f"{KEY_PREFIX}{row.id}",
            project_id=project.id,
            budget_usd=budget_usd,
            expires_at=key.expires_at,
        )
    )
    return key


def _mint_mcp_token(principal: Principal, project: Project, row: CodeSession) -> tuple[str, ApiToken]:
    """The MCP token the tool reaches the platform with, as the person (ADR 0344 §7): bound to the project,
    expiring with the session, in the answer that opens it and nowhere else."""
    raw, digest = generate_api_token()
    token = ApiToken(
        user_id=principal.user_id,
        name=f"code session {row.id[:8]}",
        hash=digest,
        scopes=list(MCP_SCOPES),
        project_id=project.id,
        expires_at=row.expires_at,
    )
    return raw, token


async def _hold(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem,
    org_slug: str,
    row: CodeSession,
) -> None:
    """Pause the item for the session (the existing control), and remember that it was this session that did
    when nobody had: a pause somebody else made is never undone by a close."""
    from ..temporal import InterpreterNotRunningError

    row.work_item_id = item.id
    if item.paused:
        return
    who = principal.display_name or principal.email
    try:
        await apply_control(
            session, principal, project, item, org_slug, "pause", f"held by the code session of {who}", None
        )
    except InterpreterNotRunningError:
        item.paused = True  # no interpreter to tell: the item is still held, the agents have nothing to run
    row.item_paused_by_session = True


async def open_session(
    session: AsyncSession, principal: Principal, organisation: Organization, body: CodeSessionOpen
) -> CodeSessionOpened:
    """Open a code session (ADR 0344 §2-§8). The caller checked the deployment's switch and that the person
    belongs to the organisation."""
    if not holds_a_person_session(principal):
        raise problem(
            403,
            "Forbidden",
            REQUIRES_SESSION,
            "a code session is opened from your own session (`tranibor login`), not from an API token: "
            "a script cannot mint model keys",
        )
    if not code_sessions_enabled_of(organisation.settings):
        raise problem(
            403,
            "Code sessions off",
            CODE_SESSIONS_OFF,
            f"code sessions are off in {organisation.slug}: its administrator turns them on",
        )
    if body.place != "local":
        raise problem(
            422,
            "Place not offered",
            PLACE_NOT_OFFERED,
            "only the `local` place is offered: the tool runs on your machine",
        )
    project = await _project(session, principal, organisation, body.project)
    item = await _item(session, project, body.work_item) if body.work_item else None
    if item is not None:
        await _check_item(session, item)
    credential, provider = await _credential(session, principal, organisation, project, body)

    settings = get_settings()
    now = utcnow()
    hours = code_session_max_hours_of(organisation.settings)
    row = CodeSession(
        id=uuid7(),
        org_id=organisation.id,
        project_id=project.id,
        user_id=principal.user_id,
        tool=body.tool,
        place=body.place,
        credential=credential,
        provider=provider,
        status="open",
        opened_at=now,
        expires_at=now + timedelta(hours=hours),
        last_seen_at=now,
        workspace_url=body.workspace_url,
        client=body.client.model_dump(exclude_none=True) if body.client is not None else None,
    )
    key: Any = None
    gateway: GatewayAdapter | None = None
    if credential == "gateway":
        if not settings.model_door_url:
            raise problem(
                409,
                "Model door not configured",
                MODEL_DOOR_NOT_CONFIGURED,
                "this deployment declares no model door (`TRANIBOR_MODEL_DOOR_URL`): a session under the "
                "organisation's key cannot reach the gateway from your machine",
            )
        row.model, gateway = await _model(session, organisation, project, body.tool, body.model)
        reservation = await _reserve(session, organisation, project)
        from .budgets import DEFAULT_FLOOR_USD

        if reservation.below(DEFAULT_FLOOR_USD):
            raise problem(
                409, "Budget spent", BUDGET_SPENT, f"no code session opens: {reservation.describe()}"
            )
        row.budget_usd = reservation.usd
    else:
        row.model = body.model  # the vendor CLI's own: the platform neither lists nor serves it
    session.add(row)
    await session.flush()
    try:
        if gateway is not None:
            ttl_s = max(60, int((_aware(row.expires_at) - now).total_seconds()))
            key = await _mint_key(
                session, gateway, row, project, item, budget_usd=float(row.budget_usd or 0.0), ttl_s=ttl_s
            )
            row.gateway_key_id = key.key_id
        raw_token, token = _mint_mcp_token(principal, project, row)
        session.add(token)
        await session.flush()
        row.mcp_token_id = token.id
        if item is not None:
            await _hold(session, principal, project, item, organisation.slug, row)
        await record(
            session,
            principal,
            "code_session.opened",
            org_id=organisation.id,
            target_type="code_session",
            target_id=row.id,
            project=project.slug,
            work_item=item.tracker_key if item is not None else None,
            tool=row.tool,
            credential=row.credential,
            model=row.model,
            budget_usd=row.budget_usd,
            expires_at=row.expires_at.isoformat(),
        )
        await _note(session, row, project, item, "opened", principal.display_name or principal.email)
        await record_activity(session, organisation.id, principal.user_id, through=CODE_SESSION)
        await session.flush()
    except BaseException:
        # A failure after the mint: the key dies with it (idempotent, ADR 0008), the transaction rolls back.
        if key is not None and gateway is not None:
            await _revoke_key(gateway, key.key_id, row.id)
        raise
    access = CodeSessionAccess(
        model_door_url=settings.model_door_url or None if credential == "gateway" else None,
        model_key=str(key.key) if key is not None else None,
        model=row.model if credential == "gateway" else None,
        mcp_url=f"{await org_base_url(organisation.slug)}/mcp/projects/{organisation.slug}:{project.slug}",
        mcp_token=raw_token,
        expires_at=row.expires_at,
        heartbeat_seconds=HEARTBEAT_SECONDS,
    )
    log.info("code_session.opened", session_id=row.id, project=project.slug, credential=credential)
    handoff = await work_item_handoff_of(session, object_store(), item, project) if item is not None else None
    return CodeSessionOpened(session=await one_dto(session, row), access=access, handoff=handoff)


# ───────────────────────────── the end of a session ─────────────────────────────


async def _revoke_key(gateway: GatewayAdapter, key_id: str, session_id: str) -> bool:
    try:
        await gateway.revoke(key_id)
    except Exception as error:  # a cleanup: the key still dies at its TTL
        log.warning("code_session.key_not_revoked", session_id=session_id, error=str(error)[:300])
        return False
    return True


async def _note(
    session: AsyncSession,
    row: CodeSession,
    project: Project,
    item: WorkItem | None,
    gesture: str,
    who: str,
    **detail: Any,
) -> None:
    """The work item's timeline: who held it, who handed it back, and how it ended. A session that holds no
    item has no timeline: its event only goes on the bus, which Activity's stream follows."""
    if item is None:
        await broadcast(
            session,
            TraniborEvent.emit(
                CODE_SESSION_EVENT,
                source="/tranibor/api",
                subject=row.id,
                project_slug=project.slug,
                project_id=project.id,
                gesture=gesture,
                code_session_id=row.id,
                by=who,
                tool=row.tool,
                credential=row.credential,
                **detail,
            ),
        )
        return
    await persist_event(
        session,
        CODE_SESSION_EVENT,
        project_id=project.id,
        project_slug=project.slug,
        work_item_id=item.id,
        subject=item.tracker_key,
        gesture=gesture,
        code_session_id=row.id,
        by=who,
        tool=row.tool,
        credential=row.credential,
        **detail,
    )


async def _end(session: AsyncSession, row: CodeSession, *, status: str, reason: str) -> None:
    """The one end of a session: its spend is booked, its key and its MCP token are revoked, and what it held
    is let go. The item stays paused: only `close` with `resume` or `rerun` lets it run again."""
    if row.gateway_key_id:
        await book_code_session_spend(session, row)
        gateway = await session_gateway(session, row.org_id, row.model, settling=True)
        revoked = await _revoke_key(gateway, row.gateway_key_id, row.id)
        key_row = (
            await session.execute(select(GatewayKeyRow).where(GatewayKeyRow.key_id == row.gateway_key_id))
        ).scalar_one_or_none()
        if key_row is not None:
            key_row.revoked = revoked
    else:
        await book_code_session_spend(session, row)
    if row.mcp_token_id:
        token = await session.get(ApiToken, row.mcp_token_id)
        if token is not None:
            await session.delete(token)
    row.status, row.reason, row.closed_at = status, reason, utcnow()


async def expire_due(
    session: AsyncSession, *, work_item_id: str | None = None, org_id: str | None = None
) -> int:
    """End the open sessions that stopped beating for twenty minutes, or are past their expiry: `expired`,
    their key and token revoked at once, the item they held released, paused (ADR 0344 §6). The sweep of the
    API's workers calls it (S104-06); a beat, an open on the same item and a read of it call it for what
    they touch. Returns how many it ended."""
    now = utcnow()
    query = select(CodeSession).where(
        CodeSession.status == "open",
        or_(
            CodeSession.expires_at <= now,
            CodeSession.last_seen_at <= now - timedelta(seconds=NO_HEARTBEAT_SECONDS),
        ),
    )
    if work_item_id is not None:
        query = query.where(CodeSession.work_item_id == work_item_id)
    if org_id is not None:
        query = query.where(CodeSession.org_id == org_id)
    rows = list((await session.execute(query)).scalars().all())
    ended = 0
    for row in rows:
        try:
            async with session.begin_nested():  # one session that cannot end does not stop the others
                await _expire(session, row)
            ended += 1
        except Exception as error:
            log.warning("code_session.expire_failed", session_id=row.id, error=str(error)[:300])
    return ended


async def _expire(session: AsyncSession, row: CodeSession) -> None:
    now = utcnow()
    reason = "expired" if _aware(row.expires_at) <= now else "no_heartbeat"
    await _end(session, row, status="expired", reason=reason)
    project, _ = await _project_of(session, row)
    item = await session.get(WorkItem, row.work_item_id) if row.work_item_id else None
    await record(
        session,
        None,
        "code_session.expired",
        org_id=row.org_id,
        target_type="code_session",
        target_id=row.id,
        project=project.slug,
        reason=reason,
    )
    await _note(session, row, project, item, "expired", "the platform", reason=reason, held=True)
    await _tell_the_owner(session, row, project, item)


async def _tell_the_owner(
    session: AsyncSession, row: CodeSession, project: Project, item: WorkItem | None
) -> None:
    """A session that ended without its person (`expired`) tells them once, in person (ADR 0246): it names no
    content, only that the key and token are gone and where the work item stands."""
    from ..tenant_host import org_base_url_of_id
    from . import personal_notices

    base = await org_base_url_of_id(session, row.org_id)
    where = f"/p/{project.slug}/items/{item.id}" if item is not None else f"/p/{project.slug}"
    await personal_notices.queue(
        session,
        org_id=row.org_id,
        user_id=row.user_id,
        kind=personal_notices.CODE_SESSION_EXPIRED,
        reference=row.id,
        payload=personal_notices.code_session_expired_of(
            url=f"{base}{where}", project_slug=project.slug, tracker_key=item.tracker_key if item else None
        ),
    )


async def _close_on_budget(session: AsyncSession, row: CodeSession) -> None:
    """The gateway says the key's cap is reached: the session closes (`budget_exceeded`), the item it holds
    released, paused. The CLI reads it on the beat that answers."""
    await _end(session, row, status="closed", reason="budget_exceeded")
    project, _ = await _project_of(session, row)
    item = await session.get(WorkItem, row.work_item_id) if row.work_item_id else None
    await record(
        session,
        None,
        "code_session.budget_exceeded",
        org_id=row.org_id,
        target_type="code_session",
        target_id=row.id,
        project=project.slug,
        spent_usd=row.spent_usd,
    )
    await _note(
        session,
        row,
        project,
        item,
        "closed",
        "the platform",
        reason="budget_exceeded",
        cost_usd=row.spent_usd,
    )


# ───────────────────────────── the person's own routes ─────────────────────────────


async def _mine(session: AsyncSession, principal: Principal, session_id: str) -> CodeSession:
    """The person's session, theirs alone: a session of another person is a 404, whatever the caller's
    role."""
    row = await session.get(CodeSession, session_id)
    if row is None or row.user_id != principal.user_id:
        raise not_found("Code session", session_id)
    return row


async def get_mine(session: AsyncSession, principal: Principal, session_id: str) -> CodeSessionDto:
    row = await _mine(session, principal, session_id)
    await _expire_if_due(session, row)
    return await one_dto(session, row)


async def _expire_if_due(session: AsyncSession, row: CodeSession) -> None:
    now = utcnow()
    if row.status == "open" and (
        _aware(row.expires_at) <= now
        or _aware(row.last_seen_at) <= now - timedelta(seconds=NO_HEARTBEAT_SECONDS)
    ):
        await _expire(session, row)


async def list_mine(
    session: AsyncSession, principal: Principal, organisation: Organization, page: Any, status: str | None
) -> CodeSessionPage:
    query = select(CodeSession).where(
        CodeSession.org_id == organisation.id, CodeSession.user_id == principal.user_id
    )
    if status is not None:
        query = query.where(CodeSession.status == status)
    rows, meta = await keyset_page(
        session, query, sort=CodeSession.opened_at, tiebreak=CodeSession.id, page=page
    )
    return CodeSessionPage(items=await dtos(session, rows), meta=meta)


async def beat(session: AsyncSession, principal: Principal, session_id: str) -> CodeSessionBeat:
    """The CLI says the session is alive. A session that is no longer `open` answers its status and why, so
    the CLI stops the tool and says it: never a 404 for its owner."""
    row = await _mine(session, principal, session_id)
    await _expire_if_due(session, row)
    if row.status == "open":
        row.last_seen_at = utcnow()
        if await _cap_reached(session, row):
            await _close_on_budget(session, row)
    return CodeSessionBeat(
        status=row.status,
        expires_at=row.expires_at,
        reason=row.reason,
        revoke_reason=row.revoke_reason,
        spent_usd=row.spent_usd,
    )


async def close(
    session: AsyncSession, principal: Principal, session_id: str, body: CodeSessionClose
) -> CodeSessionClosed:
    """The person ends the session and says what became of the work (ADR 0344 §8): the item is acted on first
    (a refusal of the control leaves the session open), then the key and the token go."""
    row = await _mine(session, principal, session_id)
    await _expire_if_due(session, row)
    if row.status != "open":
        raise problem(
            409, "Code session not open", NOT_OPEN, f"the code session already ended ({row.status})"
        )
    if row.work_item_id is None and body.then is not None:
        raise problem(
            422,
            "Nothing to hand back",
            THEN_WITHOUT_WORK_ITEM,
            "`then` is refused: this session holds no work item",
        )
    if row.work_item_id is not None and body.then is None:
        raise problem(
            422,
            "Say what becomes of the work item",
            THEN_REQUIRED,
            "`then` is required: `rerun`, `resume` or `keep` the work item this session holds",
        )
    if body.declared_tokens is not None and row.credential != "subscription":
        raise problem(
            422,
            "Tokens are measured here",
            DECLARED_TOKENS_NOT_ALLOWED,
            "`declared_tokens` is refused: this session runs on the organisation's key, whose tokens "
            "the gateway measures",
        )
    project, org_slug = await _project_of(session, row)
    item = await session.get(WorkItem, row.work_item_id) if row.work_item_id else None
    action = await _hand_back(session, principal, project, item, org_slug, body.then)
    await _end(session, row, status="closed", reason="closed")
    row.final_head, row.revisions, row.files_changed, row.pushed = (
        body.final_head,
        body.revisions,
        body.files_changed,
        body.pushed,
    )
    row.then_choice = body.then
    if body.declared_tokens is not None:
        # The person's word, kept apart from spend: no ledger line, no `spent_usd` (a subscription costs the
        # organisation nothing; ADR 0344, alternatives).
        row.tokens = body.declared_tokens.model_dump()
    await record(
        session,
        principal,
        "code_session.closed",
        org_id=row.org_id,
        target_type="code_session",
        target_id=row.id,
        project=project.slug,
        work_item=item.tracker_key if item is not None else None,
        revisions=body.revisions,
        files_changed=body.files_changed,
        pushed=body.pushed,
        then=body.then,
        work_item_action=action,
        tokens_declared=body.declared_tokens is not None,
    )
    await _note(
        session,
        row,
        project,
        item,
        "closed",
        principal.display_name or principal.email,
        then=body.then,
        revisions=body.revisions,
        pushed=body.pushed,
        duration_s=int((_aware(row.closed_at or utcnow()) - _aware(row.opened_at)).total_seconds()),
        cost_usd=row.spent_usd,
    )
    await session.flush()
    return CodeSessionClosed(
        session=await one_dto(session, row), handed_back=body.then, work_item_action=action
    )


async def _hand_back(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    item: WorkItem | None,
    org_slug: str,
    then: str | None,
) -> str | None:
    """Apply what the person chose for the item: `resume` lets the workflow go on from where it was, `rerun`
    runs the stage again, `keep` leaves it paused. Always released: no longer held by the session."""
    from ..temporal import InterpreterNotRunningError

    if item is None or item.closed_at is not None or then in (None, "keep"):
        return None
    why = "handed back by the code session of " + (principal.display_name or principal.email)
    try:
        if item.paused:
            await apply_control(session, principal, project, item, org_slug, "resume", why, None)
        if then == "rerun":
            await rerun_stage(session, principal, project, item, why)
            return "rerun_stage"
        return "resume"
    except InterpreterNotRunningError:
        log.warning("code_session.item_not_signalled", work_item=item.tracker_key, then=then)
        item.paused = False
        return None


# ───────────────────────────── the governors' routes ─────────────────────────────


def maintained(principal: Principal, org: str) -> list[str] | None:
    """The slugs of the projects the caller governs, `None` for all of them (an organisation administrator:
    all but the confidential ones they have no role on, which each caller leaves out), the empty list for
    none."""
    from tranibor_contracts import Role

    if principal.org_roles.get(org) == Role.ORG_ADMIN:
        return None
    prefix = f"{org}/"
    return [
        key.removeprefix(prefix)
        for key, role in principal.project_roles.items()
        if key.startswith(prefix)
        and principal.can(Permission.PROJECT_WRITE, org, key.removeprefix(prefix))
        and role
    ]


async def list_org(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    page: Any,
    *,
    project: str | None,
    person: str | None,
    status: str | None,
) -> CodeSessionPage:
    """The organisation's sessions, metadata only: an administrator reads all, a project maintainer those of
    their projects, any other member is refused."""
    org = organisation.slug
    if not member_of(principal, org):
        raise not_found("Organisation", org)
    governed = maintained(principal, org)
    if governed is not None and not governed:
        raise forbidden(
            "the code sessions of an organisation are read by its administrators and its project maintainers"
        )
    if governed is not None and project is not None and project not in governed:
        raise forbidden(f"you do not maintain `{project}`")
    query = select(CodeSession).where(
        CodeSession.org_id == organisation.id, CodeSession.project_id.not_in(sorted(hidden_from(principal)))
    )
    if governed is not None:
        query = query.where(
            CodeSession.project_id.in_(
                select(Project.id).where(Project.org_id == organisation.id, Project.slug.in_(governed))
            )
        )
    if project is not None:
        query = query.where(
            CodeSession.project_id.in_(
                select(Project.id).where(Project.org_id == organisation.id, Project.slug == project)
            )
        )
    if person is not None:
        query = query.where(
            CodeSession.user_id.in_(select(User.id).where(or_(User.id == person, User.email == person)))
        )
    if status is not None:
        query = query.where(CodeSession.status == status)
    rows, meta = await keyset_page(
        session, query, sort=CodeSession.opened_at, tiebreak=CodeSession.id, page=page
    )
    return CodeSessionPage(items=await dtos(session, rows), meta=meta)


async def revoke(
    session: AsyncSession, principal: Principal, organisation: Organization, session_id: str, reason: str
) -> CodeSessionDto:
    """An organisation administrator or a maintainer of the project ends someone's session (ADR 0344 §6): the
    key and the token die at once, the item stays paused and released, and the CLI learns it at its next
    beat."""
    org = organisation.slug
    if not member_of(principal, org):
        raise not_found("Organisation", org)
    row = await session.get(CodeSession, session_id)
    if row is None or row.org_id != organisation.id:
        raise not_found("Code session", session_id)
    project, _ = await _project_of(session, row)
    if not principal.can(Permission.PROJECT_WRITE, org, project.slug):
        raise forbidden(
            "revoking a code session is for the organisation's administrators and the project's maintainers"
        )
    await _expire_if_due(session, row)
    if row.status != "open":
        raise problem(
            409, "Code session not open", NOT_OPEN, f"the code session already ended ({row.status})"
        )
    item = await session.get(WorkItem, row.work_item_id) if row.work_item_id else None
    await _end(session, row, status="revoked", reason="revoked")
    who = principal.display_name or principal.email
    row.revoked_by, row.revoke_reason = who, reason
    await record(
        session,
        principal,
        "code_session.revoked",
        org_id=organisation.id,
        target_type="code_session",
        target_id=row.id,
        project=project.slug,
        user_id=row.user_id,
        reason=reason,
    )
    await _note(session, row, project, item, "revoked", who, reason=reason, held=True)
    await session.flush()
    return await one_dto(session, row)


__all__ = [
    "HEARTBEAT_SECONDS",
    "NO_HEARTBEAT_SECONDS",
    "beat",
    "book_code_session_spend",
    "close",
    "expire_due",
    "get_mine",
    "list_mine",
    "list_org",
    "open_session",
    "require_served",
    "revoke",
    "served",
]
