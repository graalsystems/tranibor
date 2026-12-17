# SPDX-License-Identifier: Apache-2.0
"""The model subscription a person lends to the platform's executors, for their own runs (ADR 0297).

A person runs the vendor's own sign-in on a machine of theirs (`claude setup-token`) and pastes what it
printed in their account. The value is sealed by the secret store under the person's own name
(`user/<user id>/subscription/<provider>`, `secret_store.lent_subscription_name`), by the one write that
takes a subscription shape (`put_lent_subscription`), and no route reads it back.

What they chose for it stands beside it (`lent_accounts`, ADR 0303): where it serves, what follows a run it
stopped, and the last stop, which the workers write (`note_stop`). An account with no row serves its person's
own space only.

Two readers, both on the workers' side: placement asks what a run's work owner lent and chose
(`lent_choices`, never a value), and the activity that starts a run opens the token of that run's work owner
(`token_for`). Never the initiator's, never another member's, never a project's.

Off unless the operator turns it on (`TRANIBOR_LENT_SUBSCRIPTIONS`): nothing can be lent, `lent_choices` is
empty and `token_for` is None. A token sealed while it was on stays its owner's to see and to withdraw.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, cast

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.account_check import merged_windows, state_now
from tranibor_core.lent_choice import ON_STOP, ORGANISATION, PROJECTS, SERVES, LentChoice, OnStop, Serves
from tranibor_core.lent_turn import TURN_BACKEND
from tranibor_core.placement import BACKEND_PROVIDERS, PLATFORM, SUBSCRIPTION_KIND
from tranibor_core.policy_ceiling import clamp, guards_model_calls, requires_guarded_calls
from tranibor_core.project_subscriptions_switch import (
    EVERY_PROJECT,
    OrgProjectSubscriptions,
    org_project_subscriptions,
)
from tranibor_core.redaction import remember_secret
from tranibor_core.secrets import SecretNotFound
from tranibor_core.subscription_credentials import LENT_TOKEN_SHAPES
from tranibor_core.subscription_stop import SUBSCRIPTION_STOPS
from tranibor_core.subscription_usage import WINDOWS, windows_of

from ..audit import record
from ..config import get_settings
from ..db.models import CostLedger, LentAccount, Organization, PolicyDef, Project, Run
from ..db.session import name_the_user
from ..errors import ApiError, conflict, not_found, unprocessable
from ..rbac import Permission, Principal
from ..secret_store import (
    NotALentSubscription,
    SecretStoreUnavailable,
    get_secret_store,
    lent_subscription_name,
)

#: The providers whose token a person may lend, in the order the account page shows them.
PROVIDERS: Final[tuple[str, ...]] = tuple(LENT_TOKEN_SHAPES)
#: The most a pasted value may be, before its shape is read: a token, never a document.
MAX_VALUE: Final = 4096
#: A person's session must be younger than this to lend a subscription (ADR 0297 §3).
FRESH_MINUTES: Final = 15
#: The days of the caller's own runs the account page sums.
USAGE_DAYS: Final = 7


@dataclass(frozen=True, slots=True)
class Usage:
    """What is known of a lent subscription's use (ADR 0304): how full its plan's windows are, whoever filled
    them, and what its person's runs and discussions used on it here over `USAGE_DAYS`."""

    measured_at: datetime | None = None
    #: A window's name, its share used now and when it is reset, in the order of `WINDOWS`.
    windows: tuple[tuple[str, float, datetime], ...] = ()
    #: Until when its person's reserve keeps their next runs off it; None when it does not.
    reserved_until: datetime | None = None
    runs: int = 0
    #: The answers of their discussions (ADR 0307); the tokens below are the runs' and theirs.
    answers: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cached: int = 0


@dataclass(frozen=True, slots=True)
class LentState:
    """What a person is told of a subscription of theirs: whether it is lent and since when, what they chose
    for it and what last stopped it. Never a value."""

    provider: str
    lent: bool
    updated_at: datetime | None = None
    serves: Serves = "personal"
    #: The slugs of the projects named that still exist.
    projects: tuple[str, ...] = ()
    on_stop: OnStop = "ask"
    stopped_reason: str | None = None
    stopped_at: datetime | None = None
    reserve_percent: int = 0
    ask: bool = False
    usage: Usage | None = None
    #: The last check its person asked for (ADR 0306), as it reads now, and since when.
    check_state: str | None = None
    checked_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Chosen:
    """What a person asks of a subscription they lend, projects by slug."""

    serves: Serves
    projects: tuple[str, ...] = ()
    on_stop: OnStop = "ask"
    reserve_percent: int = 0
    ask: bool = False


@dataclass(frozen=True, slots=True)
class Choosable:
    """A project a person may choose, and why its masking keeps a lent subscription out of it."""

    slug: str
    name: str
    refused: str | None = None


def served() -> bool:
    """Whether this deployment lets a person lend a subscription (`TRANIBOR_LENT_SUBSCRIPTIONS`)."""
    return bool(get_settings().lent_subscriptions)


def require_served() -> None:
    """404 where the operator did not turn it on: the routes are not there."""
    if not served():
        raise ApiError(
            404,
            "Not Found",
            "lending a subscription to the platform's executors is not served on this deployment "
            "(`TRANIBOR_LENT_SUBSCRIPTIONS`)",
        )


def _known(provider: str) -> str:
    if provider not in PROVIDERS:
        raise not_found("Subscription provider", provider)
    return provider


async def own_organisation(session: AsyncSession, principal: Principal, org: str) -> Organization:
    from .organisations import organisation_by_slug

    if org not in principal.org_roles:
        raise not_found("Organisation", org)
    return await organisation_by_slug(session, org)


async def _states(session: AsyncSession, org_id: str, user_id: str) -> list[LentState]:
    names = {provider: lent_subscription_name(user_id, provider) for provider in PROVIDERS}
    metas = await get_secret_store().meta(session, org_id, list(names.values()))
    chosen = await _accounts(session, org_id, user_id)
    slugs = await _slugs(session, org_id, [p for row in chosen.values() for p in row.project_ids])
    states: list[LentState] = []
    for provider, name in names.items():
        if name not in metas:
            states.append(LentState(provider, False))
            continue
        row = chosen.get(provider)
        choice = _choice(row)
        check = state_now(row.check_state, aware(row.checked_at), datetime.now(UTC)) if row else None
        states.append(
            LentState(
                provider,
                True,
                metas[name].rotated_at,
                serves=choice.serves,
                projects=tuple(sorted(slugs[p] for p in choice.project_ids if p in slugs)),
                on_stop=choice.on_stop,
                stopped_reason=choice.stopped_reason,
                stopped_at=choice.stopped_at,
                reserve_percent=choice.reserve_percent,
                ask=choice.ask,
                usage=await _usage(session, org_id, user_id, provider, row),
                check_state=check[0] if check else None,
                checked_at=check[1] if check else None,
            )
        )
    return states


async def _usage(
    session: AsyncSession, org_id: str, user_id: str, provider: str, row: LentAccount | None
) -> Usage:
    now = datetime.now(UTC)
    stored = (row.plan_usage if row is not None else None) or {}
    choice = _choice(row)
    reserved = choice.reserved(now)
    backends = [name for name, vendor in BACKEND_PROVIDERS.items() if vendor == provider]
    counted = select(
        func.count(),
        func.coalesce(func.sum(CostLedger.tokens_in), 0),
        func.coalesce(func.sum(CostLedger.tokens_out), 0),
        func.coalesce(func.sum(CostLedger.tokens_cached), 0),
    ).where(CostLedger.kind == SUBSCRIPTION_KIND, CostLedger.ts >= now - timedelta(days=USAGE_DAYS))
    by_runs = (
        await session.execute(
            counted.join(Run, Run.id == CostLedger.run_id)
            .join(Project, Project.id == Run.project_id)
            .where(
                Project.org_id == org_id,
                Run.work_owner_user_id == user_id,
                Run.executed_at == PLATFORM,
                Run.backend.in_(backends),
            )
        )
    ).one()
    by_turns = (
        await session.execute(
            counted.join(Project, Project.id == CostLedger.project_id).where(
                Project.org_id == org_id,
                CostLedger.user_id == user_id,
                CostLedger.session_id.is_not(None),
                CostLedger.provider == provider,
                CostLedger.backend == TURN_BACKEND,
            )
        )
    ).one()
    at = stored.get("at")
    return Usage(
        datetime.fromisoformat(at) if isinstance(at, str) else None,
        tuple(
            (name, choice.windows[name].now_used(now), choice.windows[name].resets_at)
            for name in WINDOWS
            if name in choice.windows
        ),
        reserved.resets_at if reserved is not None else None,
        int(by_runs[0]),
        int(by_turns[0]),
        *(int(runs) + int(turns) for runs, turns in zip(by_runs[1:], by_turns[1:], strict=True)),
    )


def aware(moment: datetime | None) -> datetime | None:
    """SQLite reads a date back without its zone; every date of these rows is UTC."""
    return moment if moment is None or moment.tzinfo is not None else moment.replace(tzinfo=UTC)


async def _accounts(session: AsyncSession, org_id: str, user_id: str) -> dict[str, LentAccount]:
    """What this person chose in this organisation, by provider: their rows and nobody else's."""
    rows = (
        await session.execute(
            select(LentAccount).where(LentAccount.org_id == org_id, LentAccount.user_id == user_id)
        )
    ).scalars()
    return {row.provider: row for row in rows}


async def account_row(session: AsyncSession, org_id: str, user_id: str, provider: str) -> LentAccount:
    """This person's row for a provider, made with the narrowest choice when they have none."""
    row = (await _accounts(session, org_id, user_id)).get(provider)
    if row is None:
        row = LentAccount(
            org_id=org_id,
            user_id=user_id,
            provider=provider,
            serves="personal",
            project_ids=[],
            on_stop="ask",
        )
        session.add(row)
    return row


async def _slugs(session: AsyncSession, org_id: str, ids: Sequence[str]) -> dict[str, str]:
    if not ids:
        return {}
    found = await session.execute(
        select(Project.id, Project.slug).where(Project.org_id == org_id, Project.id.in_(ids))
    )
    return {str(key): str(slug) for key, slug in found.tuples()}


def _choice(row: LentAccount | None) -> LentChoice:
    """A row as placement reads it; none, or a word this version does not know, is the narrowest choice."""
    if row is None:
        return LentChoice()
    return LentChoice(
        serves=cast(Serves, row.serves) if row.serves in SERVES else "personal",
        project_ids=frozenset(row.project_ids or []),
        on_stop=cast(OnStop, row.on_stop) if row.on_stop in ON_STOP else "ask",
        stopped_reason=row.stopped_reason,
        stopped_at=aware(row.stopped_at),
        reserve_percent=row.reserve_percent or 0,
        ask=bool(row.ask),
        windows=windows_of(row.plan_usage),
    )


async def _readable(session: AsyncSession, principal: Principal, organisation: Organization) -> list[Project]:
    """The organisation's projects the caller reads, by slug; never a personal space, theirs included (it is
    always served)."""
    from .personal_spaces import listed

    rows = (
        await session.execute(
            select(Project).where(Project.org_id == organisation.id, listed()).order_by(Project.slug)
        )
    ).scalars()
    return [row for row in rows if principal.can(Permission.PROJECT_READ, organisation.slug, row.slug)]


async def in_projects(
    session: AsyncSession, principal: Principal, org: str
) -> tuple[OrgProjectSubscriptions | None, list[Choosable]]:
    """What the organisation's administrator decided for projects, and the projects the caller may choose,
    each with why its masking keeps a lent subscription out (ADR 0303 §3). Nothing to choose while it is
    off, and where the deployment serves no lent subscription."""
    from .definitions import ceiling_of, policy_model

    organisation = await own_organisation(session, principal, org)
    switch = org_project_subscriptions(organisation.settings)
    if switch is None or not served():
        return switch, []
    projects = await _readable(session, principal, organisation)
    ceiling = ceiling_of(organisation)
    policies = {
        row.project_id: row
        for row in (
            await session.execute(
                select(PolicyDef)
                .where(PolicyDef.project_id.in_([p.id for p in projects]), PolicyDef.is_active.is_(True))
                .order_by(PolicyDef.version)
            )
        ).scalars()
    }

    def refused(project: Project) -> str | None:
        policy, _ = clamp(policy_model(policies.get(project.id)), ceiling)
        if not guards_model_calls(policy):
            return None
        if requires_guarded_calls(ceiling):
            return "masking_required"
        return None if switch == EVERY_PROJECT else "masked"

    return switch, [Choosable(p.slug, p.name, refused(p)) for p in projects]


async def mine(session: AsyncSession, principal: Principal, org: str) -> list[LentState]:
    """Each provider, and whether the caller lent their subscription of it in this organisation. Switched
    off, only those still sealed, which the caller may withdraw; 404 when there is none."""
    organisation = await own_organisation(session, principal, org)
    states = await _states(session, organisation.id, principal.user_id)
    if served():
        return states
    kept = [state for state in states if state.lent]
    if not kept:
        require_served()
    return kept


async def _choose(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    provider: str,
    chosen: Chosen | None,
    *,
    again: bool,
) -> None:
    """Write the caller's choice; `chosen` None keeps the one they made, or makes the narrowest. `again`: the
    token was just lent or replaced, so what stopped the one before says nothing of it."""
    row = await account_row(session, organisation.id, principal.user_id, provider)
    if chosen is not None:
        if (chosen.serves == PROJECTS) != bool(chosen.projects):
            raise unprocessable("`projects` names at least one project with `serves: projects`, else none")
        ids: dict[str, str] = {}
        if chosen.projects:
            ids = {p.slug: p.id for p in await _readable(session, principal, organisation)}
            if unknown := sorted(set(chosen.projects) - set(ids)):
                raise unprocessable(f"no project `{unknown[0]}` you can read in {organisation.slug}")
        row.serves = chosen.serves
        row.project_ids = sorted({ids[slug] for slug in chosen.projects})
        row.on_stop = chosen.on_stop
        row.reserve_percent = chosen.reserve_percent
        row.ask = chosen.ask
    if again:  # another account, perhaps: nothing known of the one before holds
        row.stopped_reason = None
        row.stopped_at = None
        row.plan_usage = None
        row.check_id = row.check_state = row.checked_at = None
    await session.flush()


async def state_of(session: AsyncSession, org_id: str, user_id: str, provider: str) -> LentState:
    _known(provider)
    return next(state for state in await _states(session, org_id, user_id) if state.provider == provider)


async def choose(
    session: AsyncSession, principal: Principal, org: str, provider: str, chosen: Chosen
) -> LentState:
    """Where the subscription the caller lent serves, and what follows a stop. 404 when none is lent."""
    require_served()
    organisation = await own_organisation(session, principal, org)
    before = await state_of(session, organisation.id, principal.user_id, _known(provider))
    if not before.lent:
        raise not_found("Lent subscription", provider)
    await _choose(session, principal, organisation, provider, chosen, again=False)
    after = await state_of(session, organisation.id, principal.user_id, provider)
    await record(
        session,
        principal,
        "subscription.chosen",
        org_id=organisation.id,
        target_type="user",
        target_id=principal.user_id,
        provider=provider,
        before=_audited(before),
        after=_audited(after),
    )
    return after


def _audited(state: LentState) -> dict[str, Any]:
    return {
        "serves": state.serves,
        "projects": list(state.projects),
        "on_stop": state.on_stop,
        "reserve_percent": state.reserve_percent,
        "ask": state.ask,
    }


async def lend(
    session: AsyncSession,
    principal: Principal,
    org: str,
    provider: str,
    value: str,
    chosen: Chosen | None = None,
) -> LentState:
    """The caller lends, or replaces, their own token. Sealed, audited by provider, never returned. A choice
    that cannot be kept is refused before anything is sealed."""
    organisation = await own_organisation(session, principal, org)
    _known(provider)
    if len(value) > MAX_VALUE:
        raise unprocessable(f"a subscription token is at most {MAX_VALUE} characters")
    store = get_secret_store()
    seal = getattr(store, "put_lent_subscription", None)
    if seal is None:
        raise conflict("this deployment's secret store cannot hold a lent subscription")
    await _choose(session, principal, organisation, provider, chosen, again=True)
    try:
        meta = await seal(session, organisation.id, principal.user_id, provider, value)
    except NotALentSubscription as refusal:
        raise unprocessable(str(refusal)) from None
    except SecretStoreUnavailable:
        raise conflict("no secrets key is configured: a subscription cannot be sealed") from None
    remember_secret(value)
    await record(
        session,
        principal,
        "subscription.lent",
        org_id=organisation.id,
        target_type="user",
        target_id=principal.user_id,
        provider=provider,
        version=meta.version,
        **({} if chosen is None else {"serves": chosen.serves, "on_stop": chosen.on_stop}),
    )
    return await state_of(session, organisation.id, principal.user_id, provider)


async def withdraw(session: AsyncSession, principal: Principal, org: str, provider: str) -> None:
    """The caller takes their token back: no later run starts on it. Withdrawing what is not lent is a 404.
    Never refused because the switch is off: the sealed token is still there, and still theirs."""
    organisation = await own_organisation(session, principal, org)
    name = lent_subscription_name(principal.user_id, _known(provider))
    if not await get_secret_store().delete(session, organisation.id, name):
        require_served()
        raise not_found("Lent subscription", provider)
    if (row := (await _accounts(session, organisation.id, principal.user_id)).get(provider)) is not None:
        await session.delete(row)  # lent again, it starts from the narrowest choice
    await record(
        session,
        principal,
        "subscription.withdrawn",
        org_id=organisation.id,
        target_type="user",
        target_id=principal.user_id,
        provider=provider,
    )


#: Why a subscription was withdrawn without its person's gesture: their organisation membership ended (#3174).
MEMBER_REMOVED: Final = "member_removed"


async def withdraw_on_leaving(
    session: AsyncSession, by: Principal | None, org_id: str, user_id: str, *, reason: str = MEMBER_REMOVED
) -> list[str]:
    """What `user_id` lent in this organisation is withdrawn, in the transaction that ended their membership
    of it: once out, they could no longer withdraw it themselves (`withdraw` answers 404 for an organisation
    the caller is not in), and nobody else can. Each provider withdrawn is audited `subscription.withdrawn`
    with `reason`, by `by` (None: the system). Whether the deployment serves lending or not, as `withdraw`.
    Returns the providers withdrawn."""
    store = get_secret_store()
    await _forget_choices(session, org_id, user_id)
    withdrawn: list[str] = []
    for provider in PROVIDERS:
        removed = await store.delete(session, org_id, lent_subscription_name(user_id, provider))
        if not removed:
            continue
        withdrawn.append(provider)
        await record(
            session,
            by,
            "subscription.withdrawn",
            org_id=org_id,
            target_type="user",
            target_id=user_id,
            provider=provider,
            reason=reason,
        )
    return withdrawn


async def _forget_choices(session: AsyncSession, org_id: str, user_id: str) -> None:
    """Delete what `user_id` chose in this organisation. `lent_accounts` is under an owner-only policy (the
    person or the platform scope): an administrator's transaction sees no row of another person's, so for the
    length of the delete it names the leaver, then names again whom it named before (#3174)."""
    before = None
    if not get_settings().is_sqlite:
        before = (await session.execute(text("SELECT current_setting('app.current_user', true)"))).scalar()
    await name_the_user(session, user_id)
    try:
        for row in (await _accounts(session, org_id, user_id)).values():
            await session.delete(row)
        # Flushed while the leaver is named: after, the DELETE would match no row under the policy.
        await session.flush()
    finally:
        await name_the_user(session, before or None)


async def lent_choices(session: AsyncSession, org_id: str, user_id: str | None) -> dict[str, LentChoice]:
    """What `user_id` lent in this organisation, by provider, and what they chose for each, for placement:
    never a value. Empty for nobody, and where the deployment does not serve it."""
    if not user_id or not served():
        return {}
    names = {provider: lent_subscription_name(user_id, provider) for provider in PROVIDERS}
    metas = await get_secret_store().meta(session, org_id, list(names.values()))
    chosen = await _accounts(session, org_id, user_id)
    return {provider: _choice(chosen.get(provider)) for provider, name in names.items() if name in metas}


async def note_stop(session: AsyncSession, org_id: str, run: Run) -> bool:
    """Record on its work owner's account that a run on their lent subscription was stopped by it, and say
    whether they chose to go on with the organisation's gateway (ADR 0303 §4). False for any other run.

    Idempotent: the moment is the run's end. A token lent again since the run started is not the one that was
    stopped: nothing is recorded against it, and the stage may run again on it."""
    reason = str((run.result or {}).get("reason") or "")
    if reason not in SUBSCRIPTION_STOPS:
        return False
    row, still = await _account_of(session, org_id, run)
    if row is None:
        return False  # lent before there was a choice, or withdrawn since: its person is asked
    if still:
        row.stopped_reason = reason
        row.stopped_at = run.ended_at or datetime.now(UTC)
        await session.flush()
    return row.on_stop == ORGANISATION


async def _account_of(session: AsyncSession, org_id: str, run: Run) -> tuple[LentAccount | None, bool]:
    """The account a run on the platform used, and whether its token is still the one the run started with;
    None for any other run, and where its person chose nothing for it."""
    provider = BACKEND_PROVIDERS.get(run.backend or "")
    if (
        run.executed_at != PLATFORM
        or run.credential != "subscription"
        or provider is None
        or run.work_owner_user_id is None
    ):
        return None, False
    row = (await _accounts(session, org_id, run.work_owner_user_id)).get(provider.value)
    if row is None:
        return None, False
    return row, await _same_token(session, row, run.started_at)


async def _same_token(session: AsyncSession, row: LentAccount, started: datetime | None) -> bool:
    """Whether the account's token is still the one in force at `started`."""
    name = lent_subscription_name(row.user_id, row.provider)
    meta = (await get_secret_store().meta(session, row.org_id, [name])).get(name)
    lent_at, started_at = aware(meta.rotated_at if meta else None), aware(started)
    return lent_at is None or started_at is None or lent_at <= started_at


async def note_usage(session: AsyncSession, org_id: str, run: Run, told: Sequence[Any]) -> None:
    """Keep what the vendor said of the plan during a run on a lent subscription (ADR 0304 §2), `told` being
    the run's `PLAN_USAGE_EVENT` lines in order. The windows it did not name are kept until they are reset: an
    answer names those that count for its model. Nothing is kept of a token replaced since."""
    now = datetime.now(UTC)
    if merged_windows(None, list(told), now) is None:
        return
    row, still = await _account_of(session, org_id, run)
    if row is not None and still:
        row.plan_usage = merged_windows(row.plan_usage, list(told), now)
        await session.flush()


async def note_answer(
    session: AsyncSession,
    org_id: str,
    user_id: str,
    provider: str,
    *,
    started: datetime,
    answered: bool,
    stop: str | None,
    told: Sequence[Any],
) -> None:
    """Keep what a discussion's turn learnt of its person's account (ADR 0307 §5), as a run's end does: what
    stopped it, or that it answers, and how full the plan is; a turn that failed for another reason says
    nothing of the account but that. Nothing against a token replaced since."""
    row = (await _accounts(session, org_id, user_id)).get(provider)
    if row is None or not await _same_token(session, row, started):
        return
    now = datetime.now(UTC)
    if answered or stop is not None:
        row.stopped_reason, row.stopped_at = stop, now if stop else None
    if (usage := merged_windows(row.plan_usage, list(told), now)) is not None:
        row.plan_usage = usage
    await session.flush()


async def token_for(
    session: AsyncSession, org_id: str, user_id: str | None, provider: str | None
) -> str | None:
    """The token `user_id` lent for `provider`, opened for the start of one of their own runs (ADR 0297 §5):
    the only read of the value. None when the deployment does not serve it, for nobody, for an unknown
    provider, when nothing is lent or when it cannot be opened; the caller then starts nothing on it."""
    if not user_id or provider not in PROVIDERS or not served():
        return None
    name = lent_subscription_name(user_id, provider)
    try:
        value = (await get_secret_store().get_many(session, org_id, [name])).get(name)
    except SecretNotFound:
        return None
    if value:
        remember_secret(value)
    return value or None


__all__ = [
    "FRESH_MINUTES",
    "MAX_VALUE",
    "PROVIDERS",
    "USAGE_DAYS",
    "Choosable",
    "Chosen",
    "LentState",
    "Usage",
    "account_row",
    "aware",
    "choose",
    "in_projects",
    "lend",
    "lent_choices",
    "mine",
    "note_answer",
    "note_stop",
    "note_usage",
    "own_organisation",
    "require_served",
    "served",
    "state_of",
    "token_for",
    "withdraw",
]
