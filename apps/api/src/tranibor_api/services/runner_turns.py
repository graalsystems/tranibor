# SPDX-License-Identifier: Apache-2.0
"""A turn of a conversation placed on its owner's runner: offered, followed from its deltas, booked without a
gateway (S89-37, ADR 0262 §11, ADR 0264 §10).

The platform's loop (`agent_sessions.respond`) is not run. The turn, as `conversations._turn` takes it:

- claims the conversation's turn as any turn does (`claim_turn`: the number, the lease, one turn at a time)
  and keeps the person's message in the row's `context` (`runner_turn`): the history is booked only with the
  answer, so a turn that fails leaves what the person read;
- places ONE `conversation_turn` offer under `turn-{conversation}-{n}` on the owner's runner
  (`outpost_runs.offer_run`), which the daemon claims and hands to `serve-turn`, and waits. Nothing is
  reserved, no key is minted, no gateway is asked, and no model is asked to title the conversation;
- follows the turn from what the runner posts: its deltas are journaled (`turn.delta`, numbered, idempotent
  by number) and handed to the client as the platform's own deltas are, in order; they are pruned from the
  journal when the turn ends, since the history keeps the answer;
- ends when the runner posts the answer, or when it cannot: an offer nobody claimed within its bound fails
  `runner_offline`, one whose lease lapsed or whose instance was revoked fails `runner_lost`, one that ended
  without an answer fails `runner_exited`, a cancel withdraws it (the daemon stops the child).

The three routes the runner speaks are the contract's (S89-08, ADR 0262 §11), under its turn token, in
`routers/agent_session_pods.py`: `turns/next` (the turn: `AgentSessionTurn`), `turns/{turn_id}/deltas`
(numbered batches) and `turns/{turn_id}` (the result); what they do is here. The result route
books the history once, the subscription's ledger line (kind `subscription`, at 0, ADR 0264 §7) and the end of
the lease, under the row's lock, in the same transaction; a second post, a post after the platform gave up
(`runner_lost`, a cancel) and a post of an earlier turn each meet 409 `lease_lost`, whatever the runner holds.

A turn answered on its person's lent AI account (ADR 0307) is the same turn, served by a runner of the
platform: `lent_turns` carries it there in the place of an offer, composes what it is told, and books its
tokens.

Where this does not reach: what the turn's tools do is `conversation_toolset`'s (S89-36); a turn token is
only as strong as `agent_session_pods._check_turn_lease`; the history is not compressed (the runner's CLI is
told what fits, `serve_turn.RECAP_CHARS`).
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Final, Protocol
from uuid import uuid4

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.enums import OfferKind, RunCredential
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_core.hosted import turn_run_id
from tranibor_core.lent_turn import TURN_BACKEND
from tranibor_core.placement import SUBSCRIPTION_KIND
from tranibor_core.text_guard import TextGuard

from ..config import get_settings
from ..db.models import AgentSessionEvent, AgentSessionRecord, Outpost, Project
from ..db.session import ALL_ORGS, release_connection
from ..errors import ApiError
from ..schemas.agent_sessions import (
    AgentOutputMessage,
    AgentOutputText,
    AgentResponse,
    AgentResponseError,
    AgentResponseUsage,
    AgentSessionHistoryMessage,
    AgentSessionTurn,
    AgentSessionTurnDelta,
    AgentSessionTurnLimits,
    AgentSessionTurnResult,
)
from . import outpost_runs
from .conversation_follow import is_note
from .conversation_placement import PROVIDER, on_a_runner
from .conversation_steps import OPT_IN, Emit, TurnObserver, observing, shown
from .conversation_turns import clear_cancel_request, is_quoted
from .discussion_mentions import MENTIONS_KEY
from .model_stream import OnDelta

log = structlog.get_logger()


#: The key of the row's `context` that holds the turn the runner is serving: `{"turn", "message"}`, and, once
#: it is answered or given up, `"result"`.
PENDING: Final = "runner_turn"
#: The journal's event of a delta the runner posted: `{"turn", "n", "text"}`. Pruned when the turn ends.
DELTA: Final = "turn.delta"
#: The journal's event of what a call of the turn showed (a step, a source, a proposal), for the person's
#: request to pass on: `{"turn", "event", "data"}`. Pruned with the deltas; the facts have rows of their own.
SHOWN: Final = "turn.shown"
#: How long an offer waits for a machine to claim it. Past it the runner is offline for this turn.
CLAIM_MINUTES: Final = 1
#: How long the claimed machine may serve a turn at most (the offer's `max_minutes`).
TURN_MINUTES: Final = 10
#: How often the turn looks at what the runner posted, in seconds.
POLL_S: Final = 0.4
#: How long the turn waits for an answer after its offer ended, in seconds: the runner posts its answer
#: before it exits, so this is only a margin for the request to land.
ENDED_GRACE_S: Final = 3.0
#: Where the runner runs the CLI: the docker mode's, which is the personal runner's default (ADR 0262 §10).
ISOLATION: Final = "container"

#: What the journal says of where a turn on its person's lent AI account ran.
LENT_ACCOUNT: Final = "lent_account"

OFFLINE: Final = "runner_offline"
LOST: Final = "runner_lost"
EXITED: Final = "runner_exited"
NOT_OFFERED: Final = "runner_not_offered"
CANCELLED: Final = "cancelled"
TIMEOUT: Final = "timeout"


# ───────────────────────── what the runner is told ─────────────────────────


def _instructions_of(record: AgentSessionRecord) -> str:
    """The rendered instructions: the conversation's first message when it is the system's own."""
    said = record.messages or []
    if not said or said[0].get("role") != "system" or is_note(said[0]):
        return ""
    return str(said[0].get("content") or "")


def history_of(record: AgentSessionRecord) -> list[dict[str, str]]:
    """What the runner is told of the conversation: the person's words and the answers, in order. A system
    message (the instructions, a note, a summary), the tool traffic and a quoted report are not the
    conversation's words."""
    return [
        {"role": str(m["role"]), "content": str(m.get("content") or "")}
        for m in record.messages or []
        if m.get("role") in ("user", "assistant")
        and m.get("content")
        and not m.get("tool_calls")
        and not is_quoted(m)
    ]


def account_of(pending: Any) -> dict[str, Any] | None:
    """The lent AI account a pending turn is answered on (ADR 0307): `provider`, `model`, `effort` and
    `guard`, never a token. None for a turn of its owner's own runner."""
    account = pending.get("account") if isinstance(pending, dict) else None
    return account if isinstance(account, dict) else None


def by_a_runner(record: AgentSessionRecord) -> bool:
    """Whether the conversation's turn speaks to the platform by its turn token: the conversation is placed on
    its owner's runner, or the turn it is taking is answered on the account they lent."""
    return on_a_runner(record) or account_of((record.context or {}).get(PENDING)) is not None


def guard_of(record: AgentSessionRecord) -> TextGuard:
    """What the platform masks in what this turn's model reads: nothing on its person's own runner."""
    account = account_of((record.context or {}).get(PENDING))
    return TextGuard.read(account.get("guard")) if account is not None else TextGuard()


def sha256_of(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


async def turn_input(
    session: AsyncSession, record: AgentSessionRecord, number: int, *, cap: int
) -> AgentSessionTurn:
    """`GET turns/next` with a turn token: the turn as the contract's `AgentSessionTurn` says it, for the turn
    the token names. The platform's history is the source of truth: the person's words and the answers, the
    last 200, with the instructions' digest and how many turns were answered before this one."""
    pending = serving(record, number)
    said = history_of(record)
    instructions = _instructions_of(record)
    return AgentSessionTurn(
        turn_id=turn_run_id(record.id, number),
        input=str(pending.get("message") or ""),
        protocol="responses",
        number=number,
        instructions=instructions,
        instructions_sha256=sha256_of(instructions),
        history=[AgentSessionHistoryMessage(role=m["role"], text=m["content"]) for m in said[-200:]],
        answered_turns=sum(1 for m in said if m["role"] == "assistant"),
        limits=AgentSessionTurnLimits(max_tool_calls=cap, max_minutes=TURN_MINUTES, builtin_web_tools=False),
    )


def api_url() -> str:
    """Where the runner calls back: its run door (`TRANIBOR_RUNNER_API_URL`) where the deployment names one,
    else the internal API, as the workers tell a run placed on a runner."""
    settings = get_settings()
    address = settings.runner_api_url or settings.internal_api_url or settings.api_url
    base = address.rstrip("/").removesuffix("/api/v1/internal")
    return f"{base}/api/v1/internal"


# ───────────────────────── what the runner posts ─────────────────────────


class TurnOverError(ApiError):
    """The turn no longer speaks for the conversation: 409 `lease_lost`."""

    def __init__(self, record: AgentSessionRecord, why: str) -> None:
        super().__init__(
            409,
            "Lease lost",
            f"this turn of conversation {record.id} no longer speaks for it: {why}",
            extra={"code": "lease_lost"},
        )


async def _locked(session: AsyncSession, conversation_id: str) -> AgentSessionRecord:
    return (
        await session.execute(
            select(AgentSessionRecord)
            .where(AgentSessionRecord.id == conversation_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


def serving(row: AgentSessionRecord, number: int) -> dict[str, Any]:
    """The pending turn of the row as it is now, or `TurnOverError`: the turn is the current one, its lease is
    live, and nothing answered it yet."""
    pending = (row.context or {}).get(PENDING)
    lease = aware(row.turn_lease_until)
    if (
        not isinstance(pending, dict)
        or pending.get("turn") != number
        or number != row.turns
        or "result" in pending
        or lease is None
        or lease <= utcnow()
    ):
        raise TurnOverError(row, "it is answered, over, or its lease has lapsed")
    return pending


async def record_deltas(
    session: AsyncSession, record: AgentSessionRecord, number: int, chunks: list[AgentSessionTurnDelta]
) -> int:
    """A batch of the turn's deltas, numbered from 1: each number is journaled once (a number already there is
    a retry and changes nothing), a number that leaves a hole after the last journaled is 409
    `delta_out_of_order` and nothing of the batch is kept. Returns the last number the journal holds. The row
    is locked, so a post cannot interleave with the answer that prunes the deltas."""
    from .agent_sessions import journal

    row = await _locked(session, record.id)
    serving(row, number)
    guard = guard_of(row)
    latest = (
        await session.execute(
            select(AgentSessionEvent.payload)
            .where(AgentSessionEvent.session_id == row.id, AgentSessionEvent.type == DELTA)
            .order_by(AgentSessionEvent.seq.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    last = int(latest["n"]) if latest is not None and latest.get("turn") == number else 0
    fresh: list[AgentSessionTurnDelta] = []
    for chunk in chunks:
        if chunk.n <= last + len(fresh):
            continue
        if chunk.n != last + len(fresh) + 1:
            raise ApiError(
                409,
                "Delta out of order",
                f"delta {chunk.n} of turn {number} leaves a hole after {last + len(fresh)}",
                extra={"code": "delta_out_of_order"},
            )
        fresh.append(chunk)
    for chunk in fresh:
        await journal(session, row, DELTA, {"turn": number, "n": chunk.n, "text": guard.text(chunk.text)})
    await release_connection(session)
    return last + len(fresh)


async def _prune(session: AsyncSession, conversation_id: str) -> None:
    await session.execute(
        delete(AgentSessionEvent).where(
            AgentSessionEvent.session_id == conversation_id, AgentSessionEvent.type.in_([DELTA, SHOWN])
        )
    )


async def shown_call(
    session: AsyncSession,
    record: AgentSessionRecord,
    number: int,
    toolset: Any,
    name: str,
    arguments: dict[str, Any],
    call: Callable[[], Awaitable[Any]],
) -> Any:
    """One tool call of the turn, with its work shown as the platform's own loop shows it (S63-52): its step,
    the sources it numbered, what it proposed. Each call is a request of its own, on any replica: what the
    turn's observer counts is kept on the row between two of them."""
    from .agent_sessions import journal

    async def emit(event: str, data: str) -> None:
        await journal(session, record, SHOWN, {"turn": number, "event": event, "data": data})
        await release_connection(session)  # seen at once by the person's request, and the row is let go

    observer = observing(
        record,
        session,
        toolset.extras,
        emit,
        frozenset(OPT_IN.values()),
        connector_tools=toolset.tools,
        connector_names=toolset.connector_names(),
    )
    assert observer is not None, "a turn is a conversation's"
    observer.restore(((record.context or {}).get(PENDING) or {}).get("work"))
    answers: list[Any] = []

    async def dispatch(_: str, __: dict[str, Any]) -> str:
        answers.append(await call())
        return str(answers[-1].text)

    await shown(observer, name, arguments, dispatch)
    row = await _locked(session, record.id)
    pending = (row.context or {}).get(PENDING)
    if isinstance(pending, dict) and pending.get("turn") == number and "result" not in pending:
        row.context = {**(row.context or {}), PENDING: {**pending, "work": observer.stored()}}
    return answers[-1]


def _answer_of(row: AgentSessionRecord, response_id: str, body: AgentSessionTurnResult) -> AgentResponse:
    text = guard_of(row).text(body.text) if body.status == "answered" else ""
    error = None
    if body.status != "answered":
        code: str = "agent_error" if body.status == "failed" else body.status
        if account_of((row.context or {}).get(PENDING)) is not None:
            from .lent_turns import CODES

            code = CODES.get(body.status, code)
        error = AgentResponseError(code=code, message=(body.error or code)[:500])
    elif not text.strip():  # an answer with nothing in it is not one: no history is kept for it
        text = ""
        error = AgentResponseError(code="agent_error", message="the runner answered with no text")
    return AgentResponse(
        id=response_id,
        session_id=row.id,
        status="completed" if error is None else "failed",
        output=[AgentOutputMessage(content=[AgentOutputText(text=text)])] if text else [],
        output_text=text,
        usage=AgentResponseUsage(turns=body.turns, tool_calls=body.tool_calls),
        error=error,
    )


async def _close(
    session: AsyncSession,
    row: AgentSessionRecord,
    number: int,
    pending: dict[str, Any],
    answer: AgentResponse,
    used: dict[str, Any] | None = None,
) -> None:
    """What both ends of a turn do under the lock: the response in the journal and left in the row for the
    waiting request (with the tokens `used`, when they are known), the deltas pruned, the lease ended."""
    from .agent_sessions import journal

    await TurnObserver(row, session).restore(pending.get("work")).close(answer.output_text)
    row.responses += 1
    row.context = {
        **(row.context or {}),
        PENDING: {**pending, "result": {"response": answer.model_dump(mode="json"), "used": used}},
    }
    await journal(
        session,
        row,
        f"response.{answer.status}",
        {
            "response_id": answer.id,
            "text": answer.output_text[:2000],
            **({"error": answer.error.model_dump()} if answer.error else {}),
        },
    )
    placement = "personal_runner" if account_of(pending) is None else LENT_ACCOUNT
    await journal(session, row, "turn.ended", {"turn": number, "cost_usd": 0.0, "placement": placement})
    await _prune(session, row.id)
    row.turn_lease_until = None
    await clear_cancel_request(session, row.id)
    await release_connection(session)


def _named(pending: dict[str, Any]) -> dict[str, Any]:
    """What the pending message names (S63-170), kept with it as the gateway's turn keeps it."""
    return {MENTIONS_KEY: pending[MENTIONS_KEY]} if pending.get(MENTIONS_KEY) else {}


async def book_result(
    session: AsyncSession, record: AgentSessionRecord, number: int, body: AgentSessionTurnResult
) -> None:
    """The runner's answer, booked once under the row's lock: the history (the person's message and the
    answer, when it answered), the response's line in the journal, a ledger line of kind `subscription` at 0
    (the vendor bills the person, ADR 0264 §7; its tokens are known on a lent account
    only, ADR 0307 §5), the deltas pruned, the lease
    ended. What the waiting turn reads back is left in the row's `context`."""
    from .conversation_search import feed
    from .costs import record_cost, subject_project_of

    row = await _locked(session, record.id)
    pending = serving(row, number)
    answer = _answer_of(row, f"resp_{uuid4().hex}", body)
    used: dict[str, Any] | None = None
    if (account := account_of(pending)) is not None:
        from . import lent_turns

        used = await lent_turns.learnt(session, row, pending, account, body)
    message = str(pending.get("message") or "")
    if answer.status == "completed":
        row.messages = [
            *(row.messages or []),
            {"role": "user", "content": message, **_named(pending)},
            {"role": "assistant", "content": answer.output_text},
        ]
        feed(row, message, answer)
    entry = await record_cost(
        session,
        project_id=row.project_id,
        work_item_id=None,
        run_id=None,
        provider=PROVIDER.value,
        model=f"{row.model} (subscription)",
        kind=SUBSCRIPTION_KIND,
        backend="prompt" if used is None else TURN_BACKEND,
        stage_role=None,
        size=None,
        **(used or {"tokens_in": 0, "tokens_out": 0, "tokens_cached": 0}),
        cost_usd=0.0,
        fx_rate=get_settings().fx_usd_eur,
    )
    entry.session_id = row.id
    entry.installation_id, entry.user_id = row.installation_id, row.user_id
    entry.agent_slug, entry.agent_version = row.agent_slug, row.agent_version
    entry.subject_project_id = await subject_project_of(session, row)  # ADR 0348 §11
    await _close(session, row, number, pending, answer, used)


async def end_without_answer(
    session: AsyncSession, record: AgentSessionRecord, number: int, code: str, message: str
) -> AgentResponse | None:
    """The platform gives the turn up (no machine, a lost lease, a cancel, the time): the person's message
    is not kept, the deltas are pruned, the lease ended, and the runner's late post meets `lease_lost`.
    `None` when the turn holds no pending record that is still unanswered (the runner's answer landed first,
    or something else removed the turn): the caller reads the answer, or `_landed` says the lease is lost. A
    lease that lapsed on the row with the turn still pending is ended here like any other."""
    row = await _locked(session, record.id)
    pending = (row.context or {}).get(PENDING)
    if (
        not isinstance(pending, dict)
        or pending.get("turn") != number
        or number != row.turns
        or "result" in pending
    ):
        await release_connection(session)
        return None
    answer = AgentResponse(
        id=f"resp_{uuid4().hex}",
        session_id=row.id,
        status="failed",
        error=AgentResponseError(code=code, message=message[:500]),
    )
    await _close(session, row, number, pending, answer)
    return answer


# ───────────────────────── the turn, as the person's request lives it ─────────────────────────


class NotPlaced(Exception):  # noqa: N818 - a refusal, named as it reads
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


async def _offer(session: AsyncSession, record: AgentSessionRecord, project: Project, number: int) -> Outpost:
    """Places the turn's offer on the owner's runner. A refusal is a failed turn with the reason's name."""
    from ..db import session as db_session

    runner = (
        await session.execute(
            select(Outpost).where(Outpost.org_id == record.org_id, Outpost.owner_user_id == record.user_id)
        )
    ).scalar_one_or_none()
    if runner is None or runner.status == "revoked":
        raise NotPlaced(
            OFFLINE,
            "the conversation's owner has no runner that can take a turn: enrol or approve one in "
            "/me/runners",
        )
    offer_id = turn_run_id(record.id, number)
    async with db_session.session_scope(orgs=ALL_ORGS) as platform:
        placed = await platform.get(Outpost, runner.id)
        assert placed is not None
        try:
            await outpost_runs.offer_run(
                platform,
                placed,
                offer_id=offer_id,
                work_owner_user_id=str(record.user_id),
                project_id=project.id,
                project_slug=project.slug,
                work_item_key=f"conversation:{record.id}",
                api_url=api_url(),
                credential=RunCredential.SUBSCRIPTION,
                provider=PROVIDER,
                isolation=ISOLATION,
                max_minutes=TURN_MINUTES,
                kind=OfferKind.CONVERSATION_TURN,
                conversation_id=record.id,
                token_subject=offer_id,
                queue_minutes=CLAIM_MINUTES,
            )
        except outpost_runs.NotOffered as refused:
            code = OFFLINE if refused.reason == outpost_runs.REVOKED else NOT_OFFERED
            raise NotPlaced(code, str(refused)) from None
    return runner


@dataclass(frozen=True, slots=True)
class _Look:
    """What the runner posted since the last look, in the journal's order, and the answer once it is there."""

    #: The journal's last row seen.
    seq: int
    #: `(event, text)`: the event is `None` for the answer's text, else what is shown of a call.
    posted: list[tuple[str | None, str]] = field(default_factory=list)
    result: dict[str, Any] | None = None


async def _looked(session: AsyncSession, record: AgentSessionRecord, number: int, after: int) -> _Look:
    """One short look: the connection is let go before the caller sleeps."""
    rows = (
        await session.execute(
            select(AgentSessionEvent.seq, AgentSessionEvent.type, AgentSessionEvent.payload)
            .where(
                AgentSessionEvent.session_id == record.id,
                AgentSessionEvent.type.in_([DELTA, SHOWN]),
                AgentSessionEvent.seq > after,
            )
            .order_by(AgentSessionEvent.seq)
        )
    ).all()
    posted: list[tuple[str | None, str]] = [
        (None, str(payload["text"])) if type_ == DELTA else (str(payload["event"]), str(payload["data"]))
        for _, type_, payload in rows
        if payload.get("turn") == number
    ]
    context = (
        await session.execute(
            select(AgentSessionRecord.context)
            .where(AgentSessionRecord.id == record.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    pending = (context or {}).get(PENDING)
    result = pending.get("result") if isinstance(pending, dict) and pending.get("turn") == number else None
    await release_connection(session)
    return _Look(rows[-1][0] if rows else after, posted, result)


class Carrier(Protocol):
    """Who takes a turn to the runner that serves it."""

    async def place(self) -> None:
        """Hands the turn over, or raises `NotPlaced`."""

    async def gone(self, session: AsyncSession) -> tuple[str, str] | None:
        """Why the turn will not be answered (a code, a sentence), or `None` while it may be."""

    async def withdraw(self) -> None:
        """Takes the turn back: its person cancelled it."""


async def _gone(runner: Outpost, offer_id: str) -> tuple[str, str] | None:
    """Why the offer will not be answered, or `None` while it may be: the offer as the platform reads it
    (`outpost_runs.status` lets a lapsed lease lose it and an unclaimed bound expire it)."""
    from ..db import session as db_session

    async with db_session.session_scope(orgs=ALL_ORGS) as platform:
        seen = await outpost_runs.status(platform, runner.id, offer_id)
    if seen is None:
        return LOST, "the offer is gone"
    state = seen.state
    if state is outpost_runs.OutpostRunState.EXPIRED:
        return OFFLINE, (
            f"no machine of your runner took the turn within {CLAIM_MINUTES} minute: it is offline, "
            "asleep or busy"
        )
    if state is outpost_runs.OutpostRunState.LOST:
        return LOST, (
            "the runner stopped answering while it served the turn (its lease lapsed, or its machine was "
            "revoked)"
        )
    if state is outpost_runs.OutpostRunState.CANCELLED:
        return CANCELLED, "the turn was withdrawn"
    if state is outpost_runs.OutpostRunState.ENDED:
        return EXITED, f"the runner's process ended (exit code {seen.exit_code}) without an answer"
    return None


async def _withdraw(outpost_id: str, offer_id: str) -> None:
    from ..db import session as db_session

    try:
        async with db_session.session_scope(orgs=ALL_ORGS) as platform:
            await outpost_runs.withdraw(platform, outpost_id, offer_id)
    except Exception as failure:  # the lease lapses by itself
        log.warning("runner_turn.not_withdrawn", offer=offer_id, error=type(failure).__name__)


async def _landed(session: AsyncSession, record: AgentSessionRecord, number: int) -> AgentResponse:
    """The runner's answer landed between the look and the decision to give up: it is the turn's. When nothing
    holds one (another process removed the turn's record or moved the turn on), the turn is `lease_lost`."""
    result = (await _looked(session, record, number, 0)).result
    if result is None:
        return AgentResponse(
            id=f"resp_{uuid4().hex}",
            session_id=record.id,
            status="failed",
            error=AgentResponseError(code="lease_lost", message="the turn no longer holds its lease"),
        )
    return AgentResponse.model_validate(result["response"])


async def _finishing[T](work: Awaitable[T]) -> T:
    """Runs a piece of work on the request's session to its end even when the turn is cancelled meanwhile
    (the cancel is raised again once it is done): a cancel that lands inside a statement would leave the
    session unusable for the cleanup that follows it."""
    task = asyncio.ensure_future(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait({task})
        raise


async def _look(session: AsyncSession, record: AgentSessionRecord, number: int, after: int) -> _Look:
    from .conversation_turns import cancel_if_requested

    await cancel_if_requested(session, record)  # a cancel another replica asked for ends the turn here
    return await _looked(session, record, number, after)


async def _withdraw_unknown(record: AgentSessionRecord, offer_id: str) -> None:
    """Withdraws the offer of a turn cancelled while it was being placed, whose runner is not known yet."""
    from ..db import session as db_session

    async with db_session.session_scope(orgs=ALL_ORGS) as platform:
        outpost_id = (
            await platform.execute(
                select(Outpost.id).where(
                    Outpost.org_id == record.org_id, Outpost.owner_user_id == record.user_id
                )
            )
        ).scalar_one_or_none()
    if outpost_id is not None:
        await _withdraw(outpost_id, offer_id)


class OwnRunner:
    """The outpost of the conversation's owner: the turn is an offer, which a machine of theirs claims."""

    def __init__(
        self, session: AsyncSession, record: AgentSessionRecord, project: Project, number: int
    ) -> None:
        self.session, self.record, self.project, self.number = session, record, project, number
        self.offer_id = turn_run_id(record.id, number)
        self.runner: Outpost | None = None

    async def place(self) -> None:
        self.runner = await _offer(self.session, self.record, self.project, self.number)

    async def gone(self, session: AsyncSession) -> tuple[str, str] | None:
        assert self.runner is not None
        return await _gone(self.runner, self.offer_id)

    async def withdraw(self) -> None:
        if self.runner is not None:
            await _withdraw(self.runner.id, self.offer_id)
        else:
            await _withdraw_unknown(self.record, self.offer_id)


async def run_turn(
    session: AsyncSession,
    record: AgentSessionRecord,
    number: int,
    carrier: Carrier,
    on_delta: OnDelta | None,
    emit: Emit | None = None,
    wants: frozenset[str] = frozenset(),
    *,
    poll_s: float | None = None,
) -> AgentResponse:
    """From the placed turn to its answer: hands it over, follows it, and returns what the runner answered or
    why nobody did. The turn's number, lease and pending message are already committed. A cancel (the task
    cancelled, or the flag another replica set) withdraws it, ends the turn and is raised again."""
    streamed, last = "", 0
    began = time.monotonic()
    ended_at: float | None = None
    try:
        try:
            await _finishing(carrier.place())
        except NotPlaced as failed:
            return await end_without_answer(
                session, record, number, failed.code, failed.message
            ) or await _landed(session, record, number)
        while True:
            await asyncio.sleep(POLL_S if poll_s is None else poll_s)
            look = await _finishing(_look(session, record, number, last))
            last = look.seq
            for event, text in look.posted:
                if event is not None:
                    if emit is not None and event in wants:
                        await emit(event, text)
                    continue
                streamed += text
                if on_delta is not None:
                    await on_delta(text)
            if look.result is not None:
                answer = AgentResponse.model_validate(look.result["response"])
                rest = answer.output_text[len(streamed) :]
                if on_delta is not None and answer.output_text.startswith(streamed) and rest:
                    await on_delta(rest)  # what the answer pruned before this look read it
                return answer
            # The look writes (it lapses a lease, closes a lost run): a cancel inside one of its statements
            # left its lock behind, and the withdrawal and the turn's end were refused (SQLite).
            gone = await _finishing(carrier.gone(session))
            if gone is None and time.monotonic() - began > (TURN_MINUTES + 1) * 60:
                gone = (TIMEOUT, f"the turn took more than {TURN_MINUTES} minutes")
            if gone is None:
                continue
            if gone[0] == EXITED:
                ended_at = ended_at or time.monotonic()
                if time.monotonic() - ended_at < ENDED_GRACE_S:
                    continue
            return await end_without_answer(session, record, number, *gone) or await _landed(
                session, record, number
            )
    except asyncio.CancelledError:
        await carrier.withdraw()
        await end_without_answer(session, record, number, CANCELLED, "the turn was cancelled")
        raise


async def settle(session: AsyncSession, record: AgentSessionRecord, number: int) -> dict[str, Any] | None:
    """The turn was read by the person's request: its pending record leaves the row, and the request's copy of
    the row is what the answer left (the history, the count). Returns the tokens it used, when known."""
    row = await _locked(session, record.id)
    context = dict(row.context or {})
    pending = context.get(PENDING)
    used: dict[str, Any] | None = None
    if isinstance(pending, dict) and pending.get("turn") == number:
        used = (pending.get("result") or {}).get("used")
        del context[PENDING]
        row.context = context
    await release_connection(session)
    await session.refresh(record)
    return used


__all__ = [
    "CLAIM_MINUTES",
    "DELTA",
    "LENT_ACCOUNT",
    "LOST",
    "OFFLINE",
    "PENDING",
    "SHOWN",
    "Carrier",
    "NotPlaced",
    "OwnRunner",
    "TurnOverError",
    "account_of",
    "book_result",
    "by_a_runner",
    "end_without_answer",
    "guard_of",
    "record_deltas",
    "run_turn",
    "serving",
    "settle",
    "sha256_of",
    "shown_call",
    "turn_input",
]
