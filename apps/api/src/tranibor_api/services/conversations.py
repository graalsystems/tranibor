# SPDX-License-Identifier: Apache-2.0
"""Durable conversations (S63-04, ADR 0134 points 2-5): a session that outlives its key.

A conversation is an `agent_sessions` row of kind `conversation`, in its opener's personal space. It holds
no gateway key: each turn reserves from what is left of the conversation's cap (and from the caps a run
meets, `reserve_budget`), mints a key `turn:<conversation>:<n>`, runs the prompt loop, and at its end reads
the key's spend, books it in the ledger with `session_id`, revokes the key. A turn the cap refuses is refused
before the model is called.

A conversation is `idle` once `idle_close_minutes` (240 by default) passed since its last activity. That
state is derived from the clock, never swept: the next message reopens it with its history, and says so
in the journal (`conversation.resumed`). It keeps the agent revision it started with.

A turn streams: with `on_delta`, every model call of the turn is read as server-sent chunks (S63-04b). Limits
(`max_turns`, `retention_until`, compression, one turn at a time, cancel) are in `conversation_turns`.

The title is written by the model from the first exchange, on the turn's key (`conversation_title`); the
first message cut at 60 characters stands in when the model cannot.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import Spend, aware

from ..audit import record as audit
from ..config import get_settings
from ..db.models import (
    AgentSessionEvent,
    AgentSessionRecord,
    AssistantInstallation,
    CostLedger,
    GatewayKeyRow,
    Organization,
    Project,
    User,
)
from ..db.session import outside_the_transaction, release_connection
from ..errors import ApiError, conflict, not_found
from ..logging import get_logger
from ..schemas.agent_sessions import (
    AgentDelta,
    AgentResponse,
    AgentResponseError,
    AgentTurnUsage,
    Conversation,
    ConversationMessage,
    ConversationMessageMention,
    ConversationSummary,
    MessageArtifact,
    UsageNotice,
)
from ..tenant_host import org_base_url
from ..turn_checks import TurnMessage, check_turn, has_turn_checks
from . import turn_drain
from .agent_sessions import (
    DEFAULT_SESSION_USD,
    ConversationTerms,
    journal,
    mint_key,
    open_session,
    reserve_budget,
    respond,
    session_gateway,
)
from .budgets import lock_budget_scopes
from .conversation_follow import NOTE_PREFIX, is_note
from .conversation_installation import apply_installation
from .conversation_instructions import render_instructions_of
from .conversation_models import refuse_by_data_class, still_choosable
from .conversation_phrases import made_files, make_phrase, note_phrase, notice_phrase
from .conversation_placement import on_a_runner, placement_of
from .conversation_report import parse_report, report_link_of
from .conversation_search import days_left, without_attachment_note, without_mention_note
from .conversation_search import feed as feed_search
from .conversation_signals import memory_written_of
from .conversation_steps import JOURNAL_USAGE, Emit
from .conversation_summary import summary_writer
from .conversation_title import model_title
from .conversation_turns import (
    DEFAULT_RETENTION_DAYS,
    claim_turn,
    clear_cancel_request,
    compress_history,
    compression_threshold,
    cut_last_exchange,
    forget_turn,
    is_quoted,
    keep_stopped_turn,
    refuse_if_not_allowed,
    register_turn,
    retention_until,
    took_cancel,
    watch_cancel,
)
from .discussion_mentions import MENTIONS_KEY
from .model_stream import OnDelta
from .spaces import refuse_if_frozen, space_of

if TYPE_CHECKING:
    from ..rbac import Principal
    from .lent_turns import Account

log = get_logger(__name__)

#: Minutes of inactivity after which a conversation is idle, when its opener names none.
DEFAULT_IDLE_CLOSE_MINUTES = 240
#: What a conversation may spend in all when its opener names no cap (USD).
DEFAULT_CONVERSATION_USD = 5.0
#: A turn's key lives this long at most: the turn's own length, not the conversation's.
TURN_KEY_TTL_S = 1800
TITLE_CHARS = 60


async def open_conversation(  # noqa: PLR0913 - the terms of a conversation, one by one
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    agent_slug: str,
    *,
    max_usd: float | None = None,
    idle_close_minutes: int | None = None,
    context: dict[str, Any] | None = None,
    installation_id: str | None = None,
    max_turns: int | None = None,
    retention_days: int | None = None,
    scope: tuple[str, str | None] = ("organisation", None),
) -> AgentSessionRecord:
    """A conversation with the agent in the caller's personal space, created on first use (S63-03).

    Nothing is reserved and no key is minted: the first turn does. Who may talk to which agent (the
    installation's audience) is the caller's to check before; this opens what it is asked to."""
    user = await session.get(User, principal.user_id)
    if user is None:
        raise not_found("User", principal.user_id)
    space = await space_of(session, organisation, user)
    if installation_id is not None:
        # The installation's policy (manifest, then its overrides) bounds the conversation; what the
        # caller names itself wins.
        from .assistant_access import conversation_policy
        from .assistants import manifest

        row = await session.get(AssistantInstallation, installation_id)
        policy = conversation_policy(await manifest(session, row), row) if row is not None else {}
        max_turns = max_turns or policy.get("max_turns")
        retention_days = retention_days or policy.get("retention_days")
        idle_close_minutes = idle_close_minutes or policy.get("idle_close_minutes")
    record = await open_session(
        session,
        principal,
        organisation,
        agent_slug,
        space,
        max_usd=None,
        conversation=ConversationTerms(
            max_usd=max_usd if max_usd is not None else DEFAULT_CONVERSATION_USD,
            idle_close_minutes=idle_close_minutes or DEFAULT_IDLE_CLOSE_MINUTES,
            context=context,
            installation_id=installation_id,
            max_turns=max_turns,
            retention_days=retention_days,
            scope_kind=scope[0],
            scope_ref=scope[1],
        ),
    )
    if installation_id is not None and record.messages:
        # S63-28: the template is rendered with the installation's config and the caller's preferences.
        await render_instructions_of(session, record, str(record.messages[0].get("content") or ""))
    # A conversation that never had a turn is purged too: its clock starts when it is opened.
    if record.retention_until is None:
        record.retention_until = retention_until(record, utcnow())
    # One row per discussion, never per turn: the gesture, never a word of it (ADR 0359).
    await audit(
        session,
        principal,
        "conversation.create",
        org_id=record.org_id,
        target_type="conversation",
        target_id=record.id,
        installation=installation_id,
    )
    return record


def conversation_cap(record: AgentSessionRecord) -> float:
    """What the conversation may spend in all, as its turn checks it first: its `max_usd`, set at opening, and
    what its person added since (`extended_usd`, S102-29)."""
    return (record.max_usd if record.max_usd is not None else DEFAULT_SESSION_USD) + record.extended_usd


def last_activity(record: AgentSessionRecord) -> datetime:
    return aware(record.last_activity_at or record.created_at) or utcnow()


def is_idle(record: AgentSessionRecord, now: datetime | None = None) -> bool:
    window = timedelta(minutes=record.idle_close_minutes or DEFAULT_IDLE_CLOSE_MINUTES)
    return record.status == "open" and (now or utcnow()) - last_activity(record) >= window


def effective_status(record: AgentSessionRecord) -> str:
    return "idle" if is_idle(record) else record.status


def derive_title(text: str) -> str:
    """A title cut from the first message: its first line, cut at a word. Deterministic, costs nothing:
    what stands in when the model's own title (`conversation_title`) cannot be had."""
    line = " ".join(text.strip().splitlines()[0].split()) if text.strip() else ""
    if len(line) <= TITLE_CHARS:
        return line or "Untitled conversation"
    cut = line[:TITLE_CHARS].rsplit(" ", 1)[0] or line[:TITLE_CHARS]
    return cut.rstrip(" ,;:.") + "..."


async def converse(  # noqa: PLR0913 - a turn's terms, one by one
    session: AsyncSession,
    record: AgentSessionRecord,
    text: str,
    *,
    on_delta: OnDelta | None = None,
    emit: Emit | None = None,
    wants: frozenset[str] = frozenset(),
    replace_last: bool = False,
    images: Sequence[str] = (),
    mentions: Sequence[dict[str, Any]] = (),
    usage_ack: str | None = None,
    usage_reason: str | None = None,
) -> AgentResponse:
    """One turn, as a task registered by conversation id so `cancel_turn` can reach it. With `on_delta`,
    the model's text is handed to it chunk by chunk as the gateway streams it. `images`: the discussion's
    images the person's message attaches (S63-93), shown to the model with it; `mentions`: what it names
    (S63-170), kept with it. `usage_ack`, `usage_reason`: the person goes on past a usage rule (ADR 0406)."""
    turn_drain.refuse_if_draining()
    _refuse_an_app_s(record)

    async def checked() -> AgentResponse:
        # Inside the task, so that Stop reaches the check as it does the turn.
        notice = await _usage_notice(session, record, text, usage_ack, usage_reason)
        answer = await _turn(session, record, text, on_delta, emit, wants, replace_last, images, mentions)
        return answer.model_copy(update={"usage_notice": notice}) if notice else answer

    task = asyncio.ensure_future(checked())
    register_turn(record.id, task)
    # A cancel may reach another replica: it leaves a flag on the row, which this one polls (S63-23).
    # A person of an app has no stop button, and the poller reads outside their wall.
    unwatched = get_settings().is_sqlite or record.app_installation_id is not None
    watcher = None if unwatched else asyncio.ensure_future(watch_cancel(record.id, task))
    try:
        return await task
    finally:
        forget_turn(record.id, task)
        if watcher is not None:
            watcher.cancel()


async def _usage_notice(
    session: AsyncSession, record: AgentSessionRecord, text: str, ack: str | None, reason: str | None
) -> UsageNotice | None:
    """What a usage rule says beside the answer; its refusals are raised (ADR 0406). A person of an app is its
    maker's customer, not the organisation's: no usage rule reads them."""
    if not has_turn_checks() or record.app_installation_id is not None:
        return None
    refuse_if_not_allowed(record)  # what costs nothing is refused first
    organisation = await session.get(Organization, record.org_id)
    if organisation is None:
        return None
    message = TurnMessage(
        org=organisation.slug,
        org_id=record.org_id,
        user_id=record.user_id,
        conversation_id=record.id,
        assistant=record.agent_slug,
        title=record.title,
        text=without_attachment_note(without_mention_note(text)),
    )
    where = f"{await org_base_url(organisation.slug)}/ask/{record.id}"
    async with outside_the_transaction(session):
        verdict = await check_turn(message, ack=ack, reason=reason, where=where)
    return UsageNotice(**verdict.shown()) if verdict else None


def _refuse_an_app_s(record: AgentSessionRecord) -> None:
    """An app's discussion takes a turn from the app's service only: elsewhere, its person's rights and tools
    would be the console's."""
    from .apps.conversations import TURN

    if record.app_installation_id is not None and TURN.get() is None:
        raise conflict("this discussion goes on in its application", extra={"code": "conversation_closed"})


async def _no_account(*_args: Any, **_kwargs: Any) -> None:
    return None


def _feed_the_search(record: AgentSessionRecord, text: str, answer: AgentResponse) -> None:
    """S63-55: the person's words and the answer, when it completed. An app's are kept for its screen only."""
    if record.app_installation_id is None:
        feed_search(record, text, answer)


def _cancelled_error(conversation_id: str) -> AgentResponseError:
    """Why a cancelled turn has no answer: a stop, or this server restarting."""
    if turn_drain.was_interrupted(conversation_id):
        return AgentResponseError(
            code="cancelled", message="the server restarted during the answer: try again"
        )
    return AgentResponseError(code="cancelled", message="the turn was cancelled")


def _cancelled_fact(conversation_id: str, number: int) -> dict[str, Any]:
    restart = {"reason": "restart"} if turn_drain.was_interrupted(conversation_id) else {}
    return {"turn": number, **restart}


async def _project_of(session: AsyncSession, record: AgentSessionRecord) -> Project:
    """The project of a conversation that still takes a turn."""
    if record.kind != "conversation" or record.status not in ("open", "idle"):
        raise conflict(
            f"conversation {record.id} is {record.status} ({record.reason}): open a new one",
            extra={"code": "conversation_closed"},
        )
    project = await session.get(Project, record.project_id)
    if project is None:
        raise not_found("Project", record.project_id)
    return project


async def _turn(  # noqa: PLR0913, PLR0915 - a turn's terms and steps, in order
    session: AsyncSession,
    record: AgentSessionRecord,
    text: str,
    on_delta: OnDelta | None,
    emit: Emit | None = None,
    wants: frozenset[str] = frozenset(),
    replace_last: bool = False,
    images: Sequence[str] = (),
    mentions: Sequence[dict[str, Any]] = (),
) -> AgentResponse:
    """Reopen an idle conversation, refuse what is refused, claim the turn, reserve, mint the turn's key,
    run the loop, settle the key."""
    from .agents import resolve_agent
    from .assistant_access import REFUSED_CAP
    from .assistant_conversations import assistant_caps
    from .budgets import DEFAULT_FLOOR_USD
    from .lent_turns import account_for
    from .model_reduction import reduce, restore

    project = await _project_of(session, record)
    # A space whose member left the organisation takes no turn, whatever answers it (ADR 0348 §10).
    await refuse_if_frozen(session, project)
    now = utcnow()
    # The installation's state and policy, read again at every turn (an installation that became
    # `incomplete` or `suspended` since the opening refuses the turn), then what is refused first.
    await apply_installation(session, record)
    refuse_if_not_allowed(record, now)  # before anything is written: no key, no model call
    resumed = await _reopen(session, record, now)
    # ADR 0389: the discussion's own model is what is judged, and what a runner or the person's account
    # runs; the cheaper one is chosen again below, for this turn only.
    restore(record)
    # The turn is activity: the deadline `respond` reads moves before it, and again when the turn ends.
    record.expires_at = now + timedelta(minutes=record.idle_close_minutes or DEFAULT_IDLE_CLOSE_MINUTES)
    if on_a_runner(record):  # never the gateway: the turn is offered to its owner's runner (S89-37)
        return await _runner_turn(
            session, record, project, text, _Read(on_delta, emit), replace_last, wants, mentions=mentions
        )
    # The revision the conversation started with, not whatever the project serves today.
    resolved = await resolve_agent(
        session, record.org_id, project.id, f"{record.agent_slug}@{record.agent_version}"
    )
    if resumed and await render_instructions_of(session, record, resolved.spec.instructions or ""):
        # S63-28: the installation's config (or the caller's preferences) changed while it was idle.
        await journal(session, record, "conversation.instructions_rendered", {"reason": "resumed"})
    # S63-92: a chosen model the organisation disabled or a rule forbade since is refused, never called;
    # judged from the database before the installation's lock, which every member's turn waits on.
    await still_choosable(session, record, project, resolved.spec)
    # ADR 0351: the model answers to the data the assistant can reach today, before any key is minted.
    await refuse_by_data_class(session, record, project, resolved.spec)
    # S89-97: the person's own AI account answers when they chose so and nothing in the turn needs the
    # gateway. It costs the organisation nothing, so no budget is asked (ADR 0307).
    # A person of an app is answered by the organisation's gateway, always.
    lending = account_for if record.app_installation_id is None else _no_account
    if account := await lending(session, record, project, resolved.spec, images=bool(images)):
        read = _Read(on_delta, emit)
        if own := await _on_their_account(
            session, record, project, text, read, replace_last, wants, account, mentions
        ):
            return own
        replace_last = False  # the turn that failed cut the last exchange already
    cap = conversation_cap(record)
    left = round(cap - record.cost_usd, 6)
    if left < DEFAULT_FLOOR_USD:
        raise ApiError(
            409,
            "Budget exhausted",
            f"the conversation's cap of ${cap:.2f} is spent (${record.cost_usd:.4f}): no turn is taken",
            # S102-28: the cap is named, so the person is told what to do (extend it).
            extra={"code": "budget_exhausted", "cap": "conversation"},
        )
    # ADR 0389: before the installation's lock, since the gateway is asked what it lists.
    await reduce(session, record, project, resolved.spec, text, images=bool(images))
    if assistant := record.installation_id or record.app_installation_id:
        # Two turns of one installation read its month and reserve from it one after the other: the lock
        # is held until the turn's key is written (below), so the second sees the first's reservation.
        await lock_budget_scopes(session, [f"assistant:{assistant}"])
    reservation = await reserve_budget(
        session,
        record.org_id,
        project,
        record.agent_slug,
        resolved.spec,
        left,
        extra_caps=await assistant_caps(session, record),
    )
    if reservation.below(DEFAULT_FLOOR_USD):
        raise ApiError(
            409,
            "Budget exhausted",
            f"the turn does not start: {reservation.describe()}",
            extra={
                "code": "budget_exhausted",
                "cap": REFUSED_CAP.get(reservation.bound_by, reservation.bound_by),
            },
        )
    # The number, the lease and `retention_until`, under the row's lock, committed before anything slow.
    number = await claim_turn(session, record, again=account is not None)
    try:
        gateway = await session_gateway(session, record.org_id, record.model)
        key = await mint_key(
            session,
            gateway,
            record,
            project,
            budget_usd=reservation.usd,
            ttl_s=TURN_KEY_TTL_S,
            run_id=f"turn:{record.id}:{number}",
        )
        # S63-95: Retry and Edit cut the last exchange only now that the turn is admitted, in the
        # transaction that commits its claim: a refused or failed turn keeps what the person read.
        cut_last_exchange(record, asked=replace_last)
        await release_connection(session)  # the number, the lease and the key's row, and the locks, end here
        await _compress_for_the_turn(session, record, text, str(key.key))
        await journal(
            session,
            record,
            "turn.started",
            # The model the turn calls (S63-92): the person's choice, or the version's.
            {
                "turn": number,
                "reserved_usd": reservation.usd,
                "bound_by": reservation.bound_by,
                "model": record.model,
                **({"reduced_from": record.reduced_from} if record.reduced_from else {}),
            },
        )
    except BaseException:
        await _end_lease(session, record)
        raise
    first = not record.messages or all(m.get("role") == "system" for m in record.messages)
    cancelled = False
    answer: AgentResponse | None = None
    began = time.monotonic()
    try:
        answer = await respond(
            session,
            record,
            project,
            [text],
            turn_key=str(key.key),
            on_delta=on_delta,
            emit=emit,
            wants=wants,
            images=images,
            mentions=mentions,
        )
        answer = answer.model_copy(update={"memory_updated": await memory_written_of(session, record.id)})
        _feed_the_search(record, text, answer)  # S63-55: the person's words and the answer, when it completed
        if first and answer.status == "completed" and record.title is None:
            # The same model, on the turn's key: its cost is the turn's. The cut message stands in.
            # A mentioned title is not the discussion's: the title is written from the person's words.
            written = await model_title(
                session, record, str(key.key), without_mention_note(text), answer.output_text
            )
            record.title = written or derive_title(without_attachment_note(text))
    except asyncio.CancelledError:
        cancelled = True
        # Tool calls already made are journaled as they happen; the half answer is not kept, the person's
        # message is (`keep_stopped_turn`, below). The turn is cancelled once: the poller, which reads the
        # request a stop also wrote, leaves its settlement alone.
        current = asyncio.current_task()
        assert current is not None
        took_cancel(current)
        current.uncancel()
    finally:
        booked = await _settle_turn(session, record, gateway, key.key_id, number, answer=answer, began=began)
        await _end_lease(session, record)
    if cancelled:
        await journal(session, record, "turn.cancelled", _cancelled_fact(record.id, number))
        if answer is None:  # not booked: the person's message and a note of the stop stay (finding 2)
            keep_stopped_turn(record, text, number, list(images), list(mentions))
        answer = AgentResponse(
            id=f"resp_{uuid4().hex}",
            session_id=record.id,
            status="failed",
            error=_cancelled_error(record.id),
        )
    assert answer is not None
    answer = answer.model_copy(update={"model": record.model})  # S63-87: what answered, for the client
    answer = _with_its_cost(answer, booked)
    if first and (answer.status == "completed" or cancelled) and record.title is None:
        # the turn was cancelled before the title was written
        record.title = derive_title(without_attachment_note(text))
    stamped = utcnow()
    record.last_activity_at = stamped
    record.retention_until = retention_until(record, stamped)
    record.expires_at = stamped + timedelta(minutes=record.idle_close_minutes or DEFAULT_IDLE_CLOSE_MINUTES)
    if cancelled:
        await release_connection(session)
    return answer


async def _reopen(session: AsyncSession, record: AgentSessionRecord, now: datetime) -> bool:
    """An idle conversation is open again for this turn; whether it was one."""
    resumed = is_idle(record, now) or record.status == "idle"
    if resumed:
        idle_for = int((now - last_activity(record)).total_seconds())
        record.status = "open"
        await journal(session, record, "conversation.resumed", {"idle_seconds": idle_for})
    return resumed


class _Read:
    """What the person is sent of a turn as it goes, and whether they were sent anything."""

    def __init__(self, on_delta: OnDelta | None, emit: Emit | None) -> None:
        self._on_delta, self._emit = on_delta, emit
        self.anything = False

    async def delta(self, text: str) -> None:
        self.anything = True
        if self._on_delta is not None:
            await self._on_delta(text)

    async def emit(self, name: str, data: str) -> None:
        self.anything = True
        if self._emit is not None:
            await self._emit(name, data)


async def _on_their_account(  # noqa: PLR0913 - a turn's terms, one by one
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    text: str,
    read: _Read,
    replace_last: bool,
    wants: frozenset[str],
    account: Account,
    mentions: Sequence[dict[str, Any]] = (),
) -> AgentResponse | None:
    """The turn on the AI account its person lent (S89-97); None when the organisation's gateway answers the
    same message instead, as they chose for an account that does not."""
    from .lent_turns import goes_on

    own = await _runner_turn(
        session, record, project, text, read, replace_last, wants, account, mentions=mentions
    )
    return None if goes_on(account, record, own, read.anything) else own


async def _runner_turn(  # noqa: PLR0913 - a turn's terms, one by one
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    text: str,
    read: _Read,
    replace_last: bool,
    wants: frozenset[str],
    account: Account | None = None,
    *,
    mentions: Sequence[dict[str, Any]] = (),
) -> AgentResponse:
    """A turn a runner serves (`runner_turns`): claimed as any turn is, handed over, followed from its deltas,
    booked by the runner's answer. The runner is its owner's (S89-37), or, with `account`, one of the
    platform's, on the AI account they lent (S89-97). No budget is reserved, no key is minted, no gateway is
    asked and no model titles the conversation."""
    from . import runner_turns
    from .lent_turns import PlatformRunner

    number = await claim_turn(session, record)
    place = "personal_runner" if account is None else runner_turns.LENT_ACCOUNT
    try:
        pending: dict[str, Any] = {"turn": number, "message": text}
        if mentions:
            pending[MENTIONS_KEY] = list(mentions)
        if account is not None:
            pending |= {"at": utcnow().isoformat(), "account": account.pending()}
        record.context = {**(record.context or {}), runner_turns.PENDING: pending}
        cut_last_exchange(record, asked=replace_last)
        await journal(session, record, "turn.started", {"turn": number, "placement": place})
        await release_connection(session)
    except BaseException:
        await _end_lease(session, record)
        raise
    first = not record.messages or all(m.get("role") == "system" for m in record.messages)
    began, cancelled = time.monotonic(), False
    answer: AgentResponse | None = None
    try:
        carrier: runner_turns.Carrier = (
            runner_turns.OwnRunner(session, record, project, number)
            if account is None
            else PlatformRunner(record, project, number)
        )
        answer = await runner_turns.run_turn(session, record, number, carrier, read.delta, read.emit, wants)
    except asyncio.CancelledError:
        cancelled = True
        asyncio.current_task().uncancel()  # type: ignore[union-attr]
    except BaseException:
        await _end_lease(session, record)  # a turn that failed here does not hold the conversation
        raise
    used = await runner_turns.settle(session, record, number) or {}
    if cancelled:
        await journal(session, record, "turn.cancelled", _cancelled_fact(record.id, number))
        if answer is None:  # the runner booked no answer: the person's message and a note of the stop stay
            keep_stopped_turn(record, text, number, mentions=list(mentions))
        answer = AgentResponse(
            id=f"resp_{uuid4().hex}",
            session_id=record.id,
            status="failed",
            error=_cancelled_error(record.id),
        )
    assert answer is not None
    answer = answer.model_copy(update={"model": record.model})
    if first and (answer.status == "completed" or cancelled) and record.title is None:
        record.title = derive_title(without_attachment_note(text))
    usage = AgentTurnUsage(
        model=record.model,
        provider_model=account.model if account is not None else None,
        input_tokens=int(used.get("tokens_in") or 0),
        cache_read_tokens=used.get("tokens_cached"),
        cache_write_tokens=used.get("tokens_cache_write"),
        output_tokens=int(used.get("tokens_out") or 0),
        tool_calls=answer.usage.tool_calls,
        credential="subscription",
        duration_s=round(time.monotonic() - began, 1),
        without_result=_without_result(answer),
    )
    await journal(session, record, JOURNAL_USAGE, usage.model_dump(exclude={"context"}))
    stamped = utcnow()
    record.last_activity_at = stamped
    record.retention_until = retention_until(record, stamped)
    record.expires_at = stamped + timedelta(minutes=record.idle_close_minutes or DEFAULT_IDLE_CLOSE_MINUTES)
    await release_connection(session)
    return answer


async def _compress_for_the_turn(
    session: AsyncSession, record: AgentSessionRecord, text: str, key: str
) -> None:
    """The history summarised on the turn's key when it no longer fits the window of the model the turn
    calls (S63-92: the chosen one), journaled as `conversation.compressed`."""
    from .model_catalogue import max_input_tokens_of

    window = await max_input_tokens_of(session, record.org_id, record.model)
    compressed = await compress_history(
        record, text, threshold=compression_threshold(window), writer=summary_writer(session, record, key)
    )
    if compressed:
        await journal(
            session,
            record,
            "conversation.compressed",
            {"turns_summarised": compressed.turns_summarised, "receipts": compressed.receipts},
        )


async def _end_lease(session: AsyncSession, record: AgentSessionRecord) -> None:
    """The turn no longer holds the conversation; committed, so the next turn (or a rollback of this
    request) does not keep it locked."""
    record.turn_lease_until = None
    try:
        await clear_cancel_request(session, record.id)
        await release_connection(session)
    except Exception as failure:  # the lease lapses by itself
        log.warning("conversation.lease_not_released", session_id=record.id, error=type(failure).__name__)


async def _settle_turn(
    session: AsyncSession,
    record: AgentSessionRecord,
    gateway: Any,
    key_id: str,
    number: int,
    *,
    answer: AgentResponse | None = None,
    began: float | None = None,
) -> AgentTurnUsage | None:
    """The turn's key ends with the turn: its spend booked with `session_id`, the key revoked, and what the
    answer cost journaled as `turn.usage` (S63-87). A failure here is logged, not raised: the key still dies
    at its TTL, and the turn's answer is not lost.

    LiteLLM writes a call's spend a little after it (batched), so a read right after the turn may find
    nothing (ADR 0289). When the gateway already shows the turn's calls, the booking is made here; else a
    task of its own waits for them off the request, and the answer does not.

    Returns the usage it journaled when it booked the turn here (S63-161: the answer of a turn without a
    result carries it); `None` when the booking is left to the task, or failed."""
    try:
        spend = await _read_spend(gateway, key_id)
        if spend is not None and _written(spend, answer):
            return await _book_turn(session, record, gateway, key_id, number, spend, answer, began)
        if get_settings().turn_spend_readback_timeout_s <= 0:
            return await _book_turn(session, record, gateway, key_id, number, spend, answer, began)
    except Exception as failure:
        log.warning(
            "conversation.turn_not_settled", session_id=record.id, turn=number, error=type(failure).__name__
        )
        return None
    held = asyncio.ensure_future(
        _settle_when_written(record.id, gateway, key_id, number, answer=answer, began=began, first=spend)
    )
    _SETTLING.add(held)  # a task nobody holds can be collected before it ends
    held.add_done_callback(_SETTLING.discard)
    return None


#: The settlements waiting for their gateway (a strong reference each, until it ends).
_SETTLING: set[asyncio.Future[None]] = set()
#: The keys a settlement is booking right now in this process (the journal says which turns are booked).
_BOOKED_KEYS: set[str] = set()


async def _read_spend(gateway: Any, key_id: str) -> Any | None:
    try:
        return await gateway.spend(key_id)
    except Exception as failure:  # the gateway does not answer: read again
        log.warning("conversation.spend_unread", key_id=key_id, error=type(failure).__name__)
        return None


def _written(spend: Any, answer: AgentResponse | None) -> bool:
    """Whether the gateway shows what the turn did: as many requests as the loop made model calls, with
    tokens. A turn that made no call (refused, cancelled first) has nothing to wait for."""
    calls = answer.usage.turns if answer is not None else 0
    if not calls and not (answer is not None and (answer.usage.input_tokens or answer.usage.output_tokens)):
        return True
    return bool(spend.tokens_in or spend.tokens_out) and int(getattr(spend, "requests", 0) or 0) >= calls


async def _settle_when_written(
    conversation_id: str,
    gateway: Any,
    key_id: str,
    number: int,
    *,
    answer: AgentResponse | None,
    began: float | None,
    first: Any | None,
) -> None:
    """Off the request, in a session of its own: reads the key's spend again, with a pause, until it shows
    the turn's calls or `turn_spend_readback_timeout_s` is out, then books it; at the timeout the loop's own
    count is booked, marked `estimated`. The key is revoked after, not before. Failures are logged: the key
    dies at its TTL."""
    from ..db.session import ALL_ORGS, session_scope
    from .apps.conversations import TURN, settlement_session

    settings = get_settings()
    step = max(settings.turn_spend_readback_step_s, 0.01)
    deadline = time.monotonic() + settings.turn_spend_readback_timeout_s
    spend, waited = first, 0
    try:
        while not (spend is not None and _written(spend, answer)) and time.monotonic() < deadline:
            await asyncio.sleep(min(step, max(deadline - time.monotonic(), 0.0)))
            waited += 1
            spend = await _read_spend(gateway, key_id) or spend
        for attempt in range(3):  # the journal's number can meet the next turn's: book again, once settled
            try:
                # An app's turn is booked behind its wall: the task copied the turn's context.
                scope = settlement_session() if TURN.get() else session_scope(orgs=ALL_ORGS)
                async with scope as session:
                    record = await session.get(AgentSessionRecord, conversation_id)
                    if record is None:  # the conversation was erased meanwhile: the key dies at its TTL
                        return
                    await _book_turn(
                        session, record, gateway, key_id, number, spend, answer, began, detached=True
                    )
                return
            except IntegrityError:
                if attempt == 2:
                    raise
    except Exception as failure:
        log.warning(
            "conversation.turn_not_settled",
            session_id=conversation_id,
            turn=number,
            error=type(failure).__name__,
            waited=waited,
        )


def _estimated(spend: Any | None, answer: AgentResponse | None) -> Spend:
    """What the loop measured, as a `Spend`, for a gateway that never showed the turn's calls."""
    said = answer.measured if answer is not None else {}
    cached = int(said.get("cache_read_input_tokens") or said.get("cached_tokens") or 0)
    return Spend(
        tokens_in=int(said.get("prompt_tokens", 0)),
        tokens_out=int(said.get("completion_tokens", 0)),
        tokens_cached=cached,
        tokens_cache_write=int(said.get("cache_creation_input_tokens", 0)),
        cost_usd=float(getattr(spend, "cost_usd", 0.0) or 0.0),
        requests=answer.usage.turns if answer is not None else 0,
        models_used=list(getattr(spend, "models_used", []) or []),
    )


async def _already_booked(session: AsyncSession, record: AgentSessionRecord, number: int) -> bool:
    rows = (
        await session.execute(
            select(AgentSessionEvent.payload).where(
                AgentSessionEvent.session_id == record.id, AgentSessionEvent.type == "turn.ended"
            )
        )
    ).scalars()
    return any((payload or {}).get("turn") == number for payload in rows)


async def _book_turn(  # noqa: PLR0913 - the turn's settlement, field by field
    session: AsyncSession,
    record: AgentSessionRecord,
    gateway: Any,
    key_id: str,
    number: int,
    gateway_spend: Any | None,
    answer: AgentResponse | None,
    began: float | None,
    *,
    detached: bool = False,
) -> AgentTurnUsage | None:
    """One turn's ledger line, once: the gateway's spend when it shows the turn, else the loop's count
    marked `estimated`; then the key is revoked, and `turn.ended` and `turn.usage` are journaled."""
    from .assistant_conversations import APP_BACKEND
    from .budget_alerts import watch_installation_month
    from .costs import record_cost, subject_project_of
    from .model_catalogue import listed_cost, priced_spend, provider_model_of

    if key_id in _BOOKED_KEYS or await _already_booked(session, record, number):
        return None  # a retry, or a second settlement: the turn is booked
    _BOOKED_KEYS.add(key_id)
    try:
        estimated = gateway_spend is None or not _written(gateway_spend, answer)
        spend: Spend = gateway_spend  # type: ignore[assignment]  # None only when estimated, replaced next
        if estimated:
            spend = _estimated(gateway_spend, answer)
            if not spend.cost_usd:
                spend = spend.model_copy(update={"cost_usd": await listed_cost(gateway, record.model, spend)})
            log.warning(
                "conversation.spend_estimated",
                session_id=record.id,
                turn=number,
                prompt_tokens=spend.tokens_in,
                completion_tokens=spend.tokens_out,
            )
        spend, _priced = await priced_spend(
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
            backend=APP_BACKEND if record.app_installation_id else "prompt",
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
        entry.session_id = record.id
        log.info(  # numbers only (S63-128): what the provider's cache did with this turn's prompt
            "conversation.prompt_cache",
            session_id=record.id,
            turn=number,
            prompt_tokens=spend.tokens_in,
            cache_read_tokens=spend.tokens_cached,
            cache_write_tokens=spend.tokens_cache_write,
        )
        entry.installation_id, entry.user_id = record.installation_id, record.user_id
        if spend.cost_usd > 0:
            watch_installation_month(session, record.installation_id)
        entry.agent_slug, entry.agent_version = record.agent_slug, record.agent_version
        entry.subject_project_id = await subject_project_of(session, record)  # ADR 0348 §11
        if detached:  # the next turn may be adding its own: add in the database, not on a stale copy
            await session.execute(
                update(AgentSessionRecord)
                .where(AgentSessionRecord.id == record.id)
                .values(cost_usd=AgentSessionRecord.cost_usd + round(spend.cost_usd, 6))
            )
        else:
            record.cost_usd = round(record.cost_usd + spend.cost_usd, 6)
        revoked = True
        try:
            await gateway.revoke(key_id)  # after the readback: the key's TTL is the net if this fails
        except Exception as error:  # a cleanup: the key still dies at its TTL
            log.warning("conversation.key_not_revoked", session_id=record.id, error=str(error)[:300])
            revoked = False
        row = (
            await session.execute(select(GatewayKeyRow).where(GatewayKeyRow.key_id == key_id))
        ).scalar_one_or_none()
        if row is not None:
            row.revoked, row.spend_usd = revoked, spend.cost_usd
        await journal(
            session,
            record,
            "turn.ended",
            {
                "turn": number,
                "cost_usd": spend.cost_usd,
                "revoked": revoked,
                **({"estimated": True} if estimated else {}),
            },
        )
        usage = _usage_of(record, spend, answer, began)
        usage.provider_model = (
            await provider_model_of(session, record.org_id, record.model) or usage.provider_model
        )
        await journal(session, record, JOURNAL_USAGE, usage.model_dump(exclude={"context"}))
        return usage
    finally:
        _BOOKED_KEYS.discard(key_id)  # in flight no more: the journal's `turn.ended` says it is booked


def _usage_of(
    record: AgentSessionRecord, spend: Any, answer: AgentResponse | None, began: float | None
) -> AgentTurnUsage:
    """The turn's cost in numbers and labels (S63-87): the gateway's tokens when it counted them (the title
    the first turn writes is on the same key), else the loop's; never a word of the exchange."""
    said = answer.usage if answer is not None else None
    used = list(getattr(spend, "models_used", []) or [])
    return AgentTurnUsage(
        model=record.model,
        provider_model=str(used[0]) if used else None,
        input_tokens=int(spend.tokens_in or (said.input_tokens if said else 0)),
        cache_read_tokens=int(spend.tokens_cached),
        cache_write_tokens=int(spend.tokens_cache_write),
        output_tokens=int(spend.tokens_out or (said.output_tokens if said else 0)),
        model_calls=said.turns if said else None,
        tool_calls=said.tool_calls if said else 0,
        cost_usd=round(float(spend.cost_usd), 6),
        duration_s=round(time.monotonic() - began, 1) if began is not None else None,
        without_result=_without_result(answer),
    )


def _with_its_cost(answer: AgentResponse, booked: AgentTurnUsage | None) -> AgentResponse:
    """S63-161: the answer of a turn that ended without a result carries what the turn cost, when its spend
    was booked before the answer went out, so the console can say it beside the reason."""
    if booked is None or not booked.without_result:
        return answer
    return answer.model_copy(update={"turn_usage": booked})


def _without_result(answer: AgentResponse | None) -> bool:
    """S63-161: whether the turn left the person nothing to read: no answer at all, a failed one (cut at the
    output limit, a model error, a refusal) or a completed one with an empty text. Its spend is booked all
    the same: the provider bills it, and a failing loop must not escape the caps."""
    return answer is None or answer.status == "failed" or not answer.output_text.strip()


async def delete_conversation(
    session: AsyncSession,
    record: AgentSessionRecord,
    principal: Principal | None = None,
    *,
    why: str | None = None,
) -> None:
    """Erases the conversation and its transcript, and the files given to it (documents, chunks, rows: one
    audit row per file, S63-69). Its ledger lines stay (the money was spent) and lose their `session_id`, as
    the foreign key's `SET NULL` says; done here too for a database without it. `principal` is `None` when
    the retention loop erases it. `why` is what the audit rows say, when it is neither of the two.

    The artifacts it wrote that nobody kept go first (S95-02, ADR 0295 §6), their bytes before their rows:
    an object store that refuses (`person_artifacts.BytesNotErasedError`, 502) erases nothing, and the
    conversation stays for the person, or the next pass, to ask again."""
    from ..object_store import object_store
    from . import person_artifacts
    from .discussion_files import erase_all

    why = why or ("conversation deleted" if principal else "retention")
    await person_artifacts.erase_of_conversation(session, object_store(), record, principal, why=why)
    await erase_all(session, record, principal, why=why)
    await session.execute(
        update(CostLedger).where(CostLedger.session_id == record.id).values(session_id=None)
    )
    await session.execute(delete(AgentSessionEvent).where(AgentSessionEvent.session_id == record.id))
    await session.delete(record)
    await session.flush()


def summary_of(record: AgentSessionRecord) -> ConversationSummary:
    return ConversationSummary(
        id=record.id,
        title=record.title,
        agent=record.agent_slug,
        agent_version=record.agent_version,
        installation_id=record.installation_id,
        scope_kind=record.scope_kind,
        scope_ref=record.scope_ref,
        status=effective_status(record),
        turns=record.turns,
        cost_usd=record.cost_usd,
        max_usd=record.max_usd,
        effort=record.effort,
        placement=placement_of(record),
        model=record.model_choice,
        resolved_model=record.model or None,
        created_at=record.created_at,
        last_activity_at=last_activity(record),
        pinned=record.pinned,
        retention_days_left=days_left(record),
        retention_days=record.retention_days or DEFAULT_RETENTION_DAYS,
    )


def conversation_of(record: AgentSessionRecord) -> Conversation:
    """The summary and what was said: the system message, the tool traffic and the third-party text quoted as
    data (S63-75) stay out. The quoted report is kept: it is parsed onto the notice that follows it, as its
    `report` (S63-78), so a client can show the summary without the quoted text passing as the person's."""
    said: list[ConversationMessage] = []
    read_at = last_activity(record)
    quoted: str | None = None
    for m in [*(record.archived_messages or []), *(record.messages or [])]:
        if is_note(m):
            text = str(m["content"])[len(NOTE_PREFIX) :]
            said.append(ConversationMessage(role="note", content=text, phrase=note_phrase(text)))
            continue
        if m.get("role") not in ("user", "assistant") or not m.get("content"):
            continue
        if m.get("tool_calls"):
            # What the model wrote before it called a tool is its working, often in English ("The routes
            # must be in app.py."): the answer is the message that calls nothing (found in production,
            # 2026-12-17). The model reads it again; the person is not shown it.
            continue
        if is_quoted(m):
            quoted = str(m["content"])
            continue
        link = report_link_of(m)
        report = parse_report(quoted, link, read_at) if quoted is not None and link else None
        quoted = None
        content = str(m["content"])
        made = made_files(content) if m["role"] == "assistant" else []
        said.append(
            ConversationMessage(
                role=m["role"],
                content=content,
                report=report,
                phrase=notice_phrase(content)
                if link
                else (make_phrase(content) if m["role"] == "assistant" else None),
                images=[str(i) for i in m.get("images") or []],
                mentions=[ConversationMessageMention(**one) for one in m.get(MENTIONS_KEY) or []],
                # What a make made (S63-152): its notice's links, checked against what the reader reads by
                # `conversation_steps.attach_to_messages`.
                artifacts=[MessageArtifact(id=a, name=name, version=v) for a, name, v in made],
            )
        )
    lease = aware(record.turn_lease_until)
    return Conversation(
        **summary_of(record).model_dump(),
        context=record.context,
        messages=said,
        turn_lease_until=lease if lease is not None and lease > utcnow() else None,
    )


async def response_events(answer: AgentResponse) -> AsyncIterator[dict[str, str]]:
    """The server-sent events of a computed answer (a `/responses` session): created, one delta, its end."""
    created = answer.model_copy(update={"output": [], "output_text": ""})
    yield {"event": "response.created", "data": created.model_dump_json()}
    if answer.output_text:
        yield {
            "event": "response.output_text.delta",
            "data": AgentDelta(response_id=answer.id, delta=answer.output_text).model_dump_json(),
        }
    yield {"event": f"response.{answer.status}", "data": answer.model_dump_json()}
