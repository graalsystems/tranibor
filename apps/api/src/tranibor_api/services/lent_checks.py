# SPDX-License-Identifier: Apache-2.0
"""A person asks whether the AI account they lent still answers, and how full its plan is (ADR 0306).

`ask` records the check on the account and starts its workflow, whose worker opens the token for one pod of
the platform (`opened`). That pod speaks as `check-{id}`: it is told its network (`network`), the vendor's
hosts and nothing else, and says how the account answered (`settle`). Each of them finds the account by
its current check only: one asked again, a token replaced or an account withdrawn since leaves the former
check nothing to read or to write.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.enums import RunCredential, SubscriptionProvider
from tranibor_core import placement
from tranibor_core.account_check import (
    FAILED,
    OK,
    RUNNING,
    STOPS,
    merged_windows,
    parse_check_run_id,
    state_now,
)
from tranibor_core.temporal_connection import organisation_scope

from ..audit import record
from ..db.models import LentAccount, Organization, Project, User
from ..db.session import ALL_ORGS, after_commit, session_scope
from ..errors import ApiError, not_found
from ..logging import get_logger
from ..rbac import Principal
from ..schemas.agents import AgentNetwork
from ..schemas.network import RunNetwork
from ..temporal import account_check_id, get_temporal
from . import lent_subscriptions as lent

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Opened:
    """What the worker needs to start a check's pod. The token is not printed with it."""

    account: LentAccount
    project_id: str
    token: str = field(repr=False)


async def ask(session: AsyncSession, principal: Principal, org: str, provider: str) -> lent.LentState:
    """The caller checks their own account. One check at a time: asked again while one is running, the answer
    is that one's."""
    lent.require_served()
    organisation = await lent.own_organisation(session, principal, org)
    org_id, user_id = organisation.id, principal.user_id
    state = await lent.state_of(session, org_id, user_id, provider)
    if not state.lent:
        raise not_found("Lent subscription", provider)
    if state.check_state == RUNNING:
        return state
    row = await lent.account_row(session, org_id, user_id, provider)
    space = await _space(session, organisation, user_id)
    check_id = str(uuid4())
    row.check_id, row.check_state, row.checked_at = check_id, RUNNING, datetime.now(UTC)
    await record(
        session,
        principal,
        "subscription.checked",
        org_id=org_id,
        target_type="user",
        target_id=user_id,
        provider=provider,
    )
    await session.flush()
    after_commit(session, partial(_start, org_id, space, check_id))
    return await lent.state_of(session, org_id, user_id, provider)


async def _start(org_id: str, project_id: str, check_id: str) -> None:
    """Once the check is committed, so that its worker finds it. One that cannot start has failed."""
    payload = {"check_id": check_id, "org_id": org_id, "project_id": project_id}
    try:
        with organisation_scope(org_id):
            await get_temporal().start_account_check(account_check_id(check_id), payload)
    except Exception as refused:
        logger.warning("subscription.check_not_started", error=str(refused)[:300])
        async with session_scope(orgs=ALL_ORGS) as session:
            await settle(session, check_id, FAILED, [])


async def _space(session: AsyncSession, organisation: Organization, user_id: str) -> str:
    """The person's own space: the project whose executor and network rules a check takes."""
    from .personal_spaces import personal_space

    user = await session.get(User, user_id)
    if user is None:
        raise not_found("User", user_id)
    return (await personal_space(session, organisation, user)).id


async def _account(session: AsyncSession, check_id: str | None) -> LentAccount | None:
    if not check_id:
        return None
    found = await session.execute(select(LentAccount).where(LentAccount.check_id == check_id))
    return found.scalar_one_or_none()


async def _running(session: AsyncSession, check_id: str | None) -> LentAccount | None:
    """The account whose current check this is, while it runs."""
    row = await _account(session, check_id)
    if row is None:
        return None
    now = state_now(row.check_state, lent.aware(row.checked_at), datetime.now(UTC))
    return row if now is not None and now[0] == RUNNING else None


async def opened(session: AsyncSession, check_id: str, project_id: str) -> Opened | None:
    """The token of the account this check asks about, for its pod alone; None when there is none to ask."""
    row = await _running(session, check_id)
    project = await session.get(Project, project_id)
    if row is None or project is None or project.org_id != row.org_id or project.owner_user_id != row.user_id:
        return None
    token = await lent.token_for(session, row.org_id, row.user_id, row.provider)
    return None if token is None else Opened(row, project_id, token)


async def running_or_gone(session: AsyncSession, run_id: str) -> LentAccount:
    row = await _running(session, parse_check_run_id(run_id))
    if row is None:
        raise ApiError(409, "Check over", "this check has ended, or another one took its place")
    return row


async def network(session: AsyncSession, run_id: str) -> RunNetwork:
    """The vendor's hosts, less what the instance, the organisation or the person's space denies."""
    from .network import project_effective_network
    from .personal_spaces import find_personal_space

    row = await running_or_gone(session, run_id)
    organisation = await session.get(Organization, row.org_id)
    user = await session.get(User, row.user_id)
    space = await find_personal_space(session, organisation, user) if organisation and user else None
    if organisation is None or space is None:
        raise not_found("Account check", run_id)
    vendor = placement.provider_hosts(RunCredential.SUBSCRIPTION, SubscriptionProvider(row.provider))
    effective, _ = await project_effective_network(session, space, AgentNetwork(domains=[]), with_repo=False)
    return RunNetwork(
        run_id=run_id,
        allow=list(vendor),
        deny=effective.deny,
        implied=list(vendor),
        per_host_per_minute=effective.per_host_per_minute,
        per_run_per_minute=effective.per_run_per_minute,
        org_per_host_per_minute=effective.org_per_host_per_minute,
        builtin_web_tools=False,
        listed=True,
        org=organisation.slug,
        project=space.slug,
    )


async def settle(session: AsyncSession, check_id: str, verdict: str, told: Sequence[Any]) -> bool:
    """Write how a check ended on its account, once; False when it had ended or is no longer the account's.

    What it learnt is what a run would have: a refusal or a limit is the account's last stop, an answer clears
    the one before, and the plan's windows are kept. A check that learnt nothing changes only itself."""
    row = await _account(session, check_id)
    if row is None or row.check_state != RUNNING:
        return False
    now = datetime.now(UTC)
    row.check_state, row.checked_at = verdict, now
    if verdict == OK:
        row.stopped_reason = row.stopped_at = None
    elif verdict in STOPS:
        row.stopped_reason, row.stopped_at = STOPS[verdict], now
    if (usage := merged_windows(row.plan_usage, list(told), now)) is not None:
        row.plan_usage = usage
    await session.flush()
    return True


__all__ = ["Opened", "ask", "network", "opened", "running_or_gone", "settle"]
