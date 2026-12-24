# SPDX-License-Identifier: Apache-2.0
"""A discussion answered on the AI account its person lent, in a runner of the platform (S89-97, ADR 0307).

The person turns it on for their account (`lent_accounts.ask`, off until then). Each turn decides for itself
(`account_for`): the model the discussion calls is the vendor's, the account is free to answer, and nothing in
the turn needs the gateway. Otherwise the turn is the gateway's, as ever. It is not kept on the conversation,
so the choice, the model and the plan may change between two turns.

A turn taken here is a runner's turn (`runner_turns`): the same token, routes and bookings as one on its
person's own machine, with a pod of the platform in its place, which a worker starts (`opened`, `told`). Three
things differ. The platform masks what it hands over itself, with the gateway's detectors, since the calls
cross no gateway (`text_guard`). The model is told what the platform's own loop tells it: the citation rule,
what is remembered, the focus card, the summary of what was left out. The tokens and the plan's windows come
back with the answer (`learnt`).

Only the vendor's own CLI ever calls the vendor with the token. It is opened by the worker, for that pod's
Secret alone; nothing here, on the row or in the workflow's payload holds it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.enums import RunCredential
from tranibor_core import utcnow
from tranibor_core.content_guard import pii_metadata
from tranibor_core.lent_choice import ORGANISATION, OnStop
from tranibor_core.lent_turn import FAILED, LIMITED, SIGNED_OUT, START
from tranibor_core.llm_guardrail import PII_METADATA_KEY, pii_setting
from tranibor_core.models import subscription_model_id
from tranibor_core.network import covered
from tranibor_core.placement import provider_hosts
from tranibor_core.project_subscriptions_switch import org_project_subscriptions
from tranibor_core.subscription_stop import SUBSCRIPTION_LIMIT, SUBSCRIPTION_LOGIN_REQUIRED
from tranibor_core.temporal_connection import organisation_scope
from tranibor_core.text_guard import TextGuard

from ..db.models import AgentSessionRecord, Organization, Project
from ..db.session import release_connection
from ..errors import not_found
from ..logging import get_logger
from ..schemas.agent_sessions import AgentResponse, AgentSessionTurn, AgentSessionTurnResult
from ..schemas.agents import AgentNetwork
from ..schemas.network import RunNetwork
from ..temporal import get_temporal, lent_turn_id
from . import lent_subscriptions as lent
from . import runner_turns
from .conversation_placement import PROVIDER, not_for_a_runner

logger = get_logger(__name__)

#: How a runner's failure reads for a turn of the platform's own runner: its person has no machine to look at.
CODES: Final[dict[str, str]] = {
    "subscription_limited": LIMITED,
    "subscription_unauthorized": SIGNED_OUT,
    "failed": FAILED,
    "not_ready": FAILED,
}
#: What such an end says of the account's next runs and turns, in the words a run's own stop uses.
STOPS: Final[dict[str, str]] = {
    "subscription_limited": SUBSCRIPTION_LIMIT,
    "subscription_unauthorized": SUBSCRIPTION_LOGIN_REQUIRED,
}


@dataclass(frozen=True, slots=True)
class Account:
    """What a turn is answered on. Never a token."""

    provider: str
    #: The vendor's own id of the discussion's model.
    model: str
    effort: str | None
    on_stop: OnStop
    guard: TextGuard

    def pending(self) -> dict[str, Any]:
        """As the turn's record on the row keeps it."""
        return {
            "provider": self.provider,
            "model": self.model,
            "effort": self.effort,
            "guard": self.guard.stored(),
        }


# ───────────────────────── whether a turn is answered there ─────────────────────────


def _guard(policy: Any) -> TextGuard | None:
    """What the project's policy has the gateway mask in a call (ADR 0084, ADR 0257 §7), for the platform to
    mask itself. None where personal data is to be refused, not masked: the gateway sees each call and can
    refuse it, the platform would only see what it hands over."""
    written = pii_metadata(policy.content) if policy.content is not None else None
    setting = pii_setting({PII_METADATA_KEY: written}) if written else None
    if written and (setting is None or setting[0] != "mask"):
        return None
    return TextGuard(bool(policy.sandbox.llm_security_analyzer), setting[1] if setting else ())


async def _vendor_model(session: AsyncSession, record: AgentSessionRecord) -> str | None:
    """The vendor's own id of the model the discussion calls, through the organisation's catalogue when its
    gateway gave it a name of its own; None for another vendor's."""
    from .model_catalogue import provider_model_of

    if (named := subscription_model_id(record.model, PROVIDER)) is not None:
        return named
    behind = await provider_model_of(session, record.org_id, record.model)
    return subscription_model_id(behind, PROVIDER) if behind else None


async def account_for(
    session: AsyncSession, record: AgentSessionRecord, project: Project, spec: Any, *, images: bool
) -> Account | None:
    """The account this turn is answered on, or None: the organisation's gateway answers it. A refusal is
    silent: the person chose a preference, and the gateway is what answers without it."""
    from .definitions import effective_policy
    from .network import project_effective_network

    if images:
        return None
    choice = (await lent.lent_choices(session, record.org_id, record.user_id)).get(PROVIDER.value)
    now = utcnow()
    if choice is None or not choice.ask or choice.resting(now) or choice.reserved(now) is not None:
        return None
    if project.owner_user_id != record.user_id:  # not their own space: as a run of theirs there (ADR 0303)
        organisation = await session.get(Organization, record.org_id)
        switch = org_project_subscriptions(organisation.settings) if organisation is not None else None
        if not switch or not choice.covers(project.id, shared=True):
            return None
    else:  # their own space: the organisation's space policy may close it to lent subscriptions (ADR 0348 §6)
        from .space_policy import lent_subscription_allowed

        if not await lent_subscription_allowed(session, record.org_id):
            return None
    if not_for_a_runner(spec) or (model := await _vendor_model(session, record)) is None:
        return None
    if (guard := _guard(await effective_policy(session, project.id))) is None:
        return None
    network, _ = await project_effective_network(session, project, AgentNetwork(domains=[]), with_repo=False)
    hosts = provider_hosts(RunCredential.SUBSCRIPTION, PROVIDER)
    if any(covered(host, network.deny) is not None for host in hosts):
        return None
    effort = record.effort or spec.effort
    return Account(
        PROVIDER.value, model, effort if effort and effort != "auto" else None, choice.on_stop, guard
    )


def goes_on(account: Account, record: AgentSessionRecord, answer: AgentResponse, shown: bool) -> bool:
    """Whether the gateway answers the same message now: its person chose so for a stop (`on_stop`), and the
    turn left nothing behind, neither a word they read nor a call."""
    return (
        account.on_stop == ORGANISATION
        and answer.error is not None
        and answer.error.code in (LIMITED, SIGNED_OUT, FAILED)
        and not shown
        and not record.turn_calls_served
    )


# ───────────────────────── the pod that serves it ─────────────────────────


class PlatformRunner:
    """A runner of the platform, started by a worker for this turn (`runner_turns.Carrier`)."""

    def __init__(self, record: AgentSessionRecord, project: Project, number: int) -> None:
        self.conversation, self.org_id = record.id, record.org_id
        self.project_id, self.number = project.id, number
        self._placed = time.monotonic()

    async def place(self) -> None:
        payload = {
            "conversation_id": self.conversation,
            "number": self.number,
            "org_id": self.org_id,
            "project_id": self.project_id,
        }
        try:
            with organisation_scope(self.org_id):
                await get_temporal().start_lent_turn(lent_turn_id(self.conversation, self.number), payload)
        except Exception as refused:
            logger.warning("conversation.lent_turn_not_started", error=str(refused)[:300])
            raise runner_turns.NotPlaced(FAILED, "no runner of the platform could be asked") from None
        self._placed = time.monotonic()

    async def gone(self, session: AsyncSession) -> tuple[str, str] | None:
        """A pod that never came to take its turn; the worker says the rest (`end_silent`)."""
        if time.monotonic() - self._placed < START.total_seconds():
            return None
        context = (
            await session.execute(
                select(AgentSessionRecord.context).where(AgentSessionRecord.id == self.conversation)
            )
        ).scalar_one()
        await release_connection(session)
        pending = (context or {}).get(runner_turns.PENDING)
        if isinstance(pending, dict) and pending.get("taken"):
            return None
        return FAILED, f"no runner of the platform took the turn within {START.total_seconds():.0f} seconds"

    async def withdraw(self) -> None:
        """Nothing to take back: the turn is over on the row, and its worker looks there."""


@dataclass(frozen=True, slots=True)
class Opened:
    """What the worker needs to start a turn's pod. The token is not printed with it."""

    provider: str
    project_id: str
    token: str = field(repr=False)


async def _pending(
    session: AsyncSession, conversation_id: str, number: int
) -> tuple[AgentSessionRecord, dict[str, Any]] | None:
    """The conversation and its turn, while that turn runs on a lent account and nothing has answered it."""
    record = await session.get(AgentSessionRecord, conversation_id, populate_existing=True)
    if record is None:
        return None
    try:
        pending = runner_turns.serving(record, number)
    except runner_turns.TurnOverError:
        return None
    return (record, pending) if runner_turns.account_of(pending) is not None else None


async def opened(session: AsyncSession, conversation_id: str, number: int) -> Opened | None:
    """The token of the turn's own person, for its pod alone; None when there is nothing to serve any more."""
    found = await _pending(session, conversation_id, number)
    if found is None:
        return None
    record, pending = found
    provider = str(pending["account"]["provider"])
    token = await lent.token_for(session, record.org_id, record.user_id, provider)
    return None if token is None else Opened(provider, record.project_id, token)


async def running(session: AsyncSession, conversation_id: str, number: int) -> bool:
    return await _pending(session, conversation_id, number) is not None


async def end_silent(session: AsyncSession, conversation_id: str, number: int) -> bool:
    """The pod is gone: a turn it left without an answer has failed. False when it had ended."""
    record = await session.get(AgentSessionRecord, conversation_id)
    if record is None:
        return False
    ended = await runner_turns.end_without_answer(
        session, record, number, FAILED, "the runner stopped before it had an answer"
    )
    return ended is not None


async def network(session: AsyncSession, conversation_id: str, number: int) -> RunNetwork:
    """The vendor's hosts, less what the instance, the organisation or the project denies: the pod's tools are
    the platform's own routes."""
    from .network import project_effective_network

    found = await _pending(session, conversation_id, number)
    if found is None:
        raise not_found("Turn", f"{conversation_id}-{number}")
    record, _ = found
    project = await session.get(Project, record.project_id)
    organisation = await session.get(Organization, record.org_id)
    if project is None or organisation is None:
        raise not_found("Turn", f"{conversation_id}-{number}")
    vendor = provider_hosts(RunCredential.SUBSCRIPTION, PROVIDER)
    effective, _ = await project_effective_network(
        session, project, AgentNetwork(domains=[]), with_repo=False
    )
    return RunNetwork(
        run_id=f"turn-{conversation_id}-{number}",
        allow=list(vendor),
        deny=effective.deny,
        implied=list(vendor),
        per_host_per_minute=effective.per_host_per_minute,
        per_run_per_minute=effective.per_run_per_minute,
        org_per_host_per_minute=effective.org_per_host_per_minute,
        builtin_web_tools=False,
        listed=True,
        org=organisation.slug,
        project=project.slug,
    )


# ───────────────────────── what its model is told ─────────────────────────


async def told(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    spec: Any,
    turn: AgentSessionTurn,
) -> AgentSessionTurn:
    """`turn` as the platform's own loop would tell it: every system message of the discussion (the rules of
    citation and reading, what is remembered, the summary of what was left out, the notes) as
    instructions, and the focus card before the person's words. Masked, all of it. The pod took its turn: the
    row says so."""
    from .conversation_platform_reads import focused
    from .conversation_toolset import turn_toolset

    pending = (record.context or {}).get(runner_turns.PENDING) or {}
    account = runner_turns.account_of(pending)
    assert account is not None, "asked of a turn on a lent account only"
    guard = runner_turns.guard_of(record)
    messages = [dict(m) for m in record.messages or []]
    toolset = await turn_toolset(session, record, spec, project, messages, by_index=True)
    extras = toolset.extras
    composed = focused({"messages": messages}, None, bool(extras.reads))["messages"]
    said = [str(m.get("content") or "") for m in composed if m.get("role") == "system"]
    instructions = guard.text("\n\n".join(part for part in said if part))[:200_000]
    card = f"{extras.focus}\n\n" if extras.focus and extras.reads else ""
    record.context = {**(record.context or {}), runner_turns.PENDING: {**pending, "taken": True}}
    return turn.model_copy(
        update={
            "input": guard.text(card + turn.input),
            "instructions": instructions,
            "instructions_sha256": runner_turns.sha256_of(instructions),
            "history": [m.model_copy(update={"text": guard.text(m.text)}) for m in turn.history or []],
            "model": account["model"],
            "effort": account.get("effort"),
            "tools_on_demand": True,
        }
    )


# ───────────────────────── what it learnt ─────────────────────────


async def learnt(
    session: AsyncSession,
    row: AgentSessionRecord,
    pending: dict[str, Any],
    account: dict[str, Any],
    body: AgentSessionTurnResult,
) -> dict[str, int]:
    """Keeps on the account what the turn says of it, and returns its tokens for the ledger."""
    windows = body.model_dump(mode="json")["windows"]
    await lent.note_answer(
        session,
        row.org_id,
        row.user_id,
        str(account["provider"]),
        started=datetime.fromisoformat(str(pending["at"])),
        answered=body.status == "answered",
        stop=STOPS.get(body.status),
        told=[{"windows": windows}] if windows else [],
    )
    return body.used.model_dump()


__all__ = [
    "CODES",
    "Account",
    "Opened",
    "PlatformRunner",
    "account_for",
    "end_silent",
    "goes_on",
    "learnt",
    "network",
    "opened",
    "running",
    "told",
]
