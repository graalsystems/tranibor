# SPDX-License-Identifier: Apache-2.0
"""A turn many clients can follow, and that outlives the one that sent it (S67-08, ADR 0154 §4, G2).

The turn runs as a task of its own, in a session of its own. Everything the sending request would stream
is published to a `TurnRun` first: `response.created`, one `response.output_text.delta` per chunk, then
`response.completed`, `response.failed` or `error`. Each event has a position (its SSE `id`, from 1), so
the sending request and any number of followers read the same list, and a follower that attaches late
replays what it missed, then waits for the rest.

- `Last-Event-ID` (or `after_seq`) is the position of the last event a client got: the stream resumes
  after it, so no delta is repeated and none is skipped.
- A client that leaves does not stop a `detach`ed turn: the task is not tied to the request, so the turn
  settles, books its spend and revokes its key exactly once, as it does when nobody ever left (ADR 0008:
  the booking lives in the turn, not in whoever watches it). Without `detach`, the sending client leaving
  still cancels the turn, as before.
- The positions live in this process, for the latest turn of each of the last `KEPT_RUNS` conversations. The
  delta text of a turn the platform runs is not journaled (the journal keeps facts, not chunks), so a turn
  that runs on another replica, or one this process no longer remembers, cannot be replayed delta by delta
  from here.
- A turn placed on its owner's runner is the exception while it runs (S89-37): the runner's deltas ARE
  journaled, numbered, until the answer prunes them, so `follow_runner_turn` follows it from the journal
  whichever replica holds the request that waits for it. Delta `n` is position `n + 1`; the answer is the
  next one. A follower that arrives after the answer meets no delta (pruned) and is given the answer whole.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Sequence
from uuid import uuid4

from sqlalchemy import select

from ..db.models import AgentSessionEvent, AgentSessionRecord
from ..db.session import ALL_ORGS, name_the_user, session_scope
from ..errors import ApiError
from ..rbac import Principal
from ..schemas.agent_sessions import AgentDelta, AgentResponse, AgentResponseError

#: Conversations whose latest turn is remembered (the oldest finished one is forgotten first).
KEPT_RUNS = 256

CREATED = "response.created"
DELTA = "response.output_text.delta"


class TurnRun:
    """The events of one turn, in order, and whoever waits for the next."""

    def __init__(self, conversation_id: str) -> None:
        self.conversation_id = conversation_id
        self.response_id = f"resp_{uuid4().hex}"
        self.events: list[tuple[str, str]] = []
        self.finished = False
        self.task: asyncio.Task[None] | None = None
        self._changed = asyncio.Condition()

    async def publish(self, name: str, data: str, *, last: bool = False) -> None:
        async with self._changed:
            self.events.append((name, data))
            self.finished = self.finished or last
            self._changed.notify_all()

    def _has_more(self, position: int) -> Callable[[], bool]:
        return lambda: len(self.events) > position or self.finished

    async def follow(self, after: int = 0) -> AsyncIterator[dict[str, str]]:
        """The events after position `after`, then the ones that come, until the turn's last."""
        position = max(after, 0)
        while True:
            async with self._changed:
                await self._changed.wait_for(self._has_more(position))
                ready = self.events[position:]
                done = self.finished
            for name, data in ready:
                position += 1
                yield {"id": str(position), "event": name, "data": data}
            if done and position >= len(self.events):
                return


_RUNS: dict[str, TurnRun] = {}


def run_of(conversation_id: str) -> TurnRun | None:
    return _RUNS.get(conversation_id)


def is_running(conversation_id: str) -> bool:
    run = _RUNS.get(conversation_id)
    return run is not None and not run.finished


def _remember(run: TurnRun) -> None:
    _RUNS[run.conversation_id] = run
    while len(_RUNS) > KEPT_RUNS:
        oldest = next((k for k, v in _RUNS.items() if v.finished and v is not run), None)
        if oldest is None:
            break
        del _RUNS[oldest]


def position_after(last_event_id: str | None, after_seq: int | None) -> int:
    """`Last-Event-ID` wins over `after_seq`; anything that is not a position counts as none."""
    for raw in (last_event_id, after_seq):
        try:
            if raw is not None and int(raw) >= 0:
                return int(raw)
        except ValueError:
            continue
    return 0


def start_turn(  # noqa: PLR0913 - a turn's terms, one by one
    principal: Principal,
    conversation_id: str,
    text: str,
    events: Sequence[str] | None = None,
    images: Sequence[str] = (),
    *,
    replace_last: bool = False,
    mentions: Sequence[dict[str, str]] = (),
    usage_ack: str | None = None,
    usage_reason: str | None = None,
    door: str | None = None,
) -> TurnRun:
    """Starts the turn as a task of its own and returns the run to read it from. `door` is the one the person
    came through (`usage_activity.person_door`), stated again on the turn's own session."""
    from .assistant_conversations import require_audience
    from .conversation_signals import with_signals
    from .conversation_steps import wanted
    from .conversations import converse
    from .my_conversations import mine
    from .usage_activity import state_door

    run = TurnRun(conversation_id)
    _remember(run)

    async def on_delta(chunk: str) -> None:
        await run.publish(DELTA, AgentDelta(response_id=run.response_id, delta=chunk).model_dump_json())

    async def emit(name: str, data: str) -> None:
        await run.publish(name, data)

    async def go() -> None:
        await run.publish(
            CREATED,
            AgentResponse(
                id=run.response_id, session_id=conversation_id, status="completed"
            ).model_dump_json(),
        )
        try:
            async with session_scope(orgs=list(principal.org_roles)) as session:
                await name_the_user(session, principal.user_id)
                state_door(session, principal.user_id, door)
                record = await mine(session, principal, conversation_id)
                await require_audience(session, principal, record)
                answer = await with_signals(
                    session,
                    await converse(
                        session,
                        record,
                        text,
                        on_delta=on_delta,
                        emit=emit,
                        wants=wanted(events),
                        replace_last=replace_last,
                        images=images,
                        mentions=mentions,
                        usage_ack=usage_ack,
                        usage_reason=usage_reason,
                    ),
                )
            await run.publish(f"response.{answer.status}", answer.model_dump_json(), last=True)
        except ApiError as refused:
            await run.publish(
                "error",
                json.dumps(
                    {
                        "status": refused.status_code,
                        "detail": refused.detail,
                        **({"code": refused.extra["code"]} if refused.extra.get("code") else {}),
                        # S102-28: a budget refusal names its cap, so the person is told what to do.
                        **({"cap": refused.extra["cap"]} if refused.extra.get("cap") else {}),
                        # ADR 0406: a usage rule's refusal says which rule, and how the person goes on.
                        **({"usage": refused.extra["usage"]} if refused.extra.get("usage") else {}),
                    }
                ),
                last=True,
            )
        except asyncio.CancelledError:
            # A cancelled turn settles `failed` / `cancelled` in `converse`; this is the task itself ending.
            if not run.finished:
                await run.publish("error", json.dumps({"status": 499, "detail": "cancelled"}), last=True)
            raise
        except BaseException:
            if not run.finished:
                await run.publish(
                    "error", json.dumps({"status": 500, "detail": "the turn failed"}), last=True
                )
            raise

    run.task = asyncio.ensure_future(go())
    return run


#: How often a follower of a runner's turn looks at the journal, in seconds.
FOLLOW_POLL_S = 0.4


async def _runner_turn_state(conversation_id: str) -> tuple[list[tuple[int, str]], bool]:
    """The deltas the runner posted so far (`(n, text)`, in order), and whether its turn still runs: the
    row names a pending turn that nothing answered, under a live lease."""
    from tranibor_core import utcnow
    from tranibor_core.domain import aware

    from .runner_turns import DELTA, PENDING

    async with session_scope(orgs=ALL_ORGS) as session:
        row = (
            await session.execute(
                select(AgentSessionRecord.context, AgentSessionRecord.turn_lease_until).where(
                    AgentSessionRecord.id == conversation_id
                )
            )
        ).one_or_none()
        payloads = (
            await session.execute(
                select(AgentSessionEvent.payload)
                .where(AgentSessionEvent.session_id == conversation_id, AgentSessionEvent.type == DELTA)
                .order_by(AgentSessionEvent.seq)
            )
        ).scalars()
        deltas = [(int(p["n"]), str(p["text"])) for p in payloads]
    if row is None:
        return [], False
    pending = (row[0] or {}).get(PENDING)
    lease = aware(row[1])
    running = isinstance(pending, dict) and "result" not in pending and lease is not None and lease > utcnow()
    return deltas, bool(running)


async def _runner_turn_answer(conversation_id: str, response_id: str) -> AgentResponse:
    """How the latest turn ended, from the journal's last `response.*` line (and the last answer in the
    history when it completed): what a follower that watched the deltas is given as the last event."""
    async with session_scope(orgs=ALL_ORGS) as session:
        last = (
            await session.execute(
                select(AgentSessionEvent.type, AgentSessionEvent.payload)
                .where(
                    AgentSessionEvent.session_id == conversation_id,
                    AgentSessionEvent.type.in_(["response.completed", "response.failed"]),
                )
                .order_by(AgentSessionEvent.seq.desc())
                .limit(1)
            )
        ).one_or_none()
        record = await session.get(AgentSessionRecord, conversation_id)
        said = next(
            (
                str(m["content"])
                for m in reversed((record.messages if record else None) or [])
                if m.get("role") == "assistant" and m.get("content")
            ),
            "",
        )
    if last is not None and last[0] == "response.failed":
        error = (last[1] or {}).get("error") or {"code": "agent_error", "message": "the turn failed"}
        return AgentResponse(
            id=response_id,
            session_id=conversation_id,
            status="failed",
            error=AgentResponseError.model_validate(error),
        )
    return AgentResponse(id=response_id, session_id=conversation_id, status="completed", output_text=said)


async def follow_runner_turn(
    conversation_id: str, after: int = 0, *, poll_s: float | None = None
) -> AsyncIterator[dict[str, str]]:
    """The turn of a conversation placed on its owner's runner, followed from the journal: `response.created`,
    each delta the runner posted, then the answer (`response.completed` or `response.failed`), from position
    `after`. It does not depend on the replica that waits for the turn."""
    response_id = f"resp_{uuid4().hex}"
    position = 1
    if after < position:
        created = AgentResponse(id=response_id, session_id=conversation_id, status="completed")
        yield {"id": "1", "event": CREATED, "data": created.model_dump_json()}
    seen = 0
    while True:
        deltas, running = await _runner_turn_state(conversation_id)
        for n, text in deltas:
            if n <= seen:
                continue
            seen = n
            position = n + 1
            if position > after:
                yield {
                    "id": str(position),
                    "event": DELTA,
                    "data": AgentDelta(response_id=response_id, delta=text).model_dump_json(),
                }
        if not running:
            answer = await _runner_turn_answer(conversation_id, response_id)
            yield {
                "id": str(position + 1),
                "event": f"response.{answer.status}",
                "data": answer.model_dump_json(),
            }
            return
        await asyncio.sleep(FOLLOW_POLL_S if poll_s is None else poll_s)
