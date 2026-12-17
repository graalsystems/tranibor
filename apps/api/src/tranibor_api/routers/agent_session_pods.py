# SPDX-License-Identifier: Apache-2.0
"""What a hosted session's pod reads and writes (S41-11, ADR 0080 §10): `/internal/agent-sessions/{id}`.

The pod's runner speaks with the token its workflow minted for it, whose subject is
`session-{id}`: a run's token, or another session's, is refused here. The tools routes also take the
`turn-{id}-{n}` token of a conversation placed on its owner's personal runner (S89-35, ADR 0262 §11), for
that turn only: placed so, the turn's own number, under its live lease, before it is answered (the answer
ends the lease); otherwise 409 `lease_lost`. Three routes of the pod take it besides the tools routes,
for that turn only and as the contract says (S89-37, `services.runner_turns`): `turns/next` reads the turn,
`turns/{turn_id}/deltas` streams its answer, `turns/{turn_id}` posts its result; no other route does. The
runner takes its stage
input (no key, no token in it), the next turn, posts the container's answer, and relays the
container's tool calls, which go through the courtier as a prompt session's do.

The long poll of `turns/next` holds no transaction while it waits: each look is a short one of its
own, so a response committing its turn is never blocked by the pod waiting for it.

A container that serves `invocations_ws` (S41-21) is reached through the same journal: the pod reads
the caller's frames from `socket/next`, the same way, and posts the container's to `socket/out`.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

import jwt
from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.domain import aware
from tranibor_core.hosted import parse_turn_run_id

from ..db.models import AgentSessionRecord, Project
from ..db.session import ALL_ORGS, allow_release_during_calls, limit_to_organisations, session_scope
from ..deps import Db
from ..errors import ApiError, forbidden, not_found, unauthorized
from ..schemas.agent_sessions import (
    AgentSessionSocketNext,
    AgentSessionSocketOut,
    AgentSessionSocketRecorded,
    AgentSessionToolAnswer,
    AgentSessionToolCall,
    AgentSessionTools,
    AgentSessionTurn,
    AgentSessionTurnDeltas,
    AgentSessionTurnDeltasRecorded,
    AgentSessionTurnResult,
)
from ..security import verify_run_token
from ..services import lent_turns
from ..services.agent_hosted_sessions import POLL_S, answer_turn, next_turn, session_run_id
from ..services.agent_session_sockets import record_out, socket_frames, write
from ..services.conversation_toolset import TurnToolset
from ..services.runner_turns import (
    PENDING,
    account_of,
    book_result,
    by_a_runner,
    guard_of,
    record_deltas,
    shown_call,
    turn_input,
)

router = APIRouter(tags=["internal"], prefix="/internal")

#: The longest a runner's `turns/next` may wait, in seconds.
MAX_WAIT_S = 30.0


def _claims(authorization: str | None) -> Any:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized("missing session token")
    try:
        return verify_run_token(authorization.split(" ", 1)[1].strip())
    except jwt.PyJWTError as exc:
        raise forbidden(f"invalid session token: {exc}") from exc


async def _record_of(session: AsyncSession, id: str) -> AgentSessionRecord:
    # The token's scope is the session it names, not an organisation (as a run's, `run_claims`).
    await limit_to_organisations(session, ALL_ORGS)
    record = await session.get(AgentSessionRecord, id)
    if record is None:
        raise not_found("Agent session", id)
    return record


async def session_pod_record(
    id: str, session: Db, authorization: Annotated[str | None, Header()] = None
) -> AgentSessionRecord:
    """The session THIS token was minted for; any other token (a turn's included) is refused."""
    claims = _claims(authorization)
    if claims.run_id != session_run_id(id):
        raise forbidden("this token belongs to another run or another session")
    return await _record_of(session, id)


def lease_lost(record: AgentSessionRecord, why: str) -> ApiError:
    return ApiError(
        409,
        "Lease lost",
        f"this turn of conversation {record.id} no longer speaks for it: {why}",
        extra={"code": "lease_lost"},
    )


async def turn_or_session_pod_record(
    id: str, session: Db, authorization: Annotated[str | None, Header()] = None
) -> AgentSessionRecord:
    """The tools routes' caller: a hosted session's pod (its `session-{id}` token), or the runner of a
    conversation's turn (its `turn-{id}-{n}` token), which is held to its turn: the conversation is placed
    on a runner, `n` is its current turn, that turn's lease is live (the answer ends it). Another
    conversation's turn token is refused 403, a turn that is over 409 `lease_lost`."""
    claims = _claims(authorization)
    if claims.run_id == session_run_id(id):
        return await _record_of(session, id)
    turn = parse_turn_run_id(claims.run_id)
    if turn is None or turn[0] != id:
        raise forbidden("this token belongs to another run or another session")
    record = await _record_of(session, id)
    _check_turn_lease(record, turn[1])
    return record


def _check_turn_lease(record: AgentSessionRecord, number: int) -> None:
    """The turn token's three conditions on the row as it is now: placed on a runner, `number` is the
    current turn, its lease is live."""
    lease = aware(record.turn_lease_until)
    if not by_a_runner(record):
        raise lease_lost(record, "no runner serves it")
    if number != record.turns:
        raise lease_lost(record, f"its turn is {record.turns}, not {number}")
    if lease is None or lease <= utcnow():
        raise lease_lost(record, "the turn is answered or its lease has lapsed")


def _turn_of(authorization: str | None) -> int | None:
    """The turn number of a `turn-{id}-{n}` token, None for a pod's (already verified by the dependency)."""
    turn = parse_turn_run_id(_claims(authorization).run_id)
    return None if turn is None else turn[1]


def _turn_still_speaks(record: AgentSessionRecord, number: int) -> Callable[[AsyncSession], Awaitable[None]]:
    """The turn's lease read again where the call is booked (S89-35): the connector was awaited with no
    connection held, so the answer or a lapse may have landed meanwhile. The row is read afresh under a
    lock, so the booking that follows is serialized with the end of the turn."""

    async def check(db: AsyncSession) -> None:
        fresh = (
            await db.execute(
                select(AgentSessionRecord)
                .where(AgentSessionRecord.id == record.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        _check_turn_lease(fresh, number)

    return check


SessionPod = Annotated[AgentSessionRecord, Depends(session_pod_record)]
ToolsCaller = Annotated[AgentSessionRecord, Depends(turn_or_session_pod_record)]


def _gone(record: AgentSessionRecord) -> ApiError:
    return ApiError(410, "Session ended", f"session {record.id} is {record.status} ({record.reason})")


async def _project(session: AsyncSession, record: AgentSessionRecord) -> Project:
    project = await session.get(Project, record.project_id)
    if project is None:
        raise not_found("Project of the session", record.id)
    return project


async def _spec(session: AsyncSession, record: AgentSessionRecord, project: Project) -> Any:
    from ..services.agents import resolve_agent

    served = f"{record.agent_slug}@{record.agent_version}"
    return (await resolve_agent(session, record.org_id, project.id, served)).spec


async def _toolset(session: AsyncSession, record: AgentSessionRecord, project: Project) -> TurnToolset:
    """What the session may call: a conversation's turn toolset (the one `respond` offers its model, S89-36),
    a hosted session's connector tools (it has no conversation of its own)."""
    from ..services.conversation_toolset import turn_toolset

    spec = await _spec(session, record, project)
    # Every tool the discussion reaches, for a CLI that loads the ones it uses (ADR 0307 §4).
    every = _on_an_account(record)
    return await turn_toolset(session, record, spec, project, list(record.messages or []), by_index=every)


@router.get("/agent-sessions/{id}/input", operation_id="getAgentSessionInput")
async def get_session_input(id: str, session: Db, record: SessionPod) -> dict[str, Any]:
    """The stage input the pod's workflow wrote: what the runner and the container are told."""
    if record.stage_input is None:
        raise not_found("Stage input of the session", id)
    return dict(record.stage_input)


@router.get(
    "/agent-sessions/{id}/turns/next",
    response_model=AgentSessionTurn,
    operation_id="nextAgentSessionTurn",
    responses={204: {"description": "no turn waits"}, 410: {"description": "the session ended"}},
)
async def get_next_turn(
    id: str,
    session: Db,
    record: ToolsCaller,
    authorization: Annotated[str | None, Header()] = None,
    wait: Annotated[float, Query(ge=0, le=MAX_WAIT_S)] = 0.0,
) -> Any:
    """The oldest turn waiting for the pod; with `wait`, up to that many seconds for one to come. With a
    conversation's turn token, the turn that token was minted for (S89-37, ADR 0262 §11), which is there
    already: no wait."""
    number = _turn_of(authorization)
    if number is not None:
        return await _read_runner_turn(session, record, number)
    if record.status != "open":
        raise _gone(record)
    org_id = record.org_id
    await session.commit()  # the request's own transaction holds nothing while it waits
    deadline = time.monotonic() + wait
    while True:
        async with session_scope(orgs=ALL_ORGS) as db:
            current = await db.get(AgentSessionRecord, id)
            if current is None or current.org_id != org_id:
                raise not_found("Agent session", id)
            if current.status != "open":
                raise _gone(current)
            turn = await next_turn(db, current)
        if turn is not None:
            return turn
        if time.monotonic() >= deadline:
            return Response(status_code=status.HTTP_204_NO_CONTENT)
        await asyncio.sleep(POLL_S)


async def _read_runner_turn(
    session: AsyncSession, record: AgentSessionRecord, number: int
) -> AgentSessionTurn:
    """A conversation's turn, as its runner reads it: instructions, the platform's history, the person's
    message, the bounds. The turn's own tool cap is the policy's, 0 for none."""
    from tranibor_core.policy import PolicyEngine

    from ..services.definitions import effective_policy

    project = await _project(session, record)
    cap = PolicyEngine(await effective_policy(session, project.id)).max_tool_calls_per_run()
    turn = await turn_input(session, record, number, cap=cap)
    if not _on_an_account(record):
        return turn
    return await lent_turns.told(session, record, project, await _spec(session, record, project), turn)


def _on_an_account(record: AgentSessionRecord) -> bool:
    """Whether the turn being served is answered on its person's lent AI account (ADR 0307)."""
    return account_of((record.context or {}).get(PENDING)) is not None


def _own_turn(turn_id: str, authorization: str | None) -> int | None:
    """The number of the turn a turn token speaks for, once `turn_id` is that turn's: a turn token names its
    own turn only (403 for any other id); a pod's token names none (`None`)."""
    number = _turn_of(authorization)
    if number is not None and _claims(authorization).run_id != turn_id:
        raise forbidden("this token belongs to another turn")
    return number


@router.post(
    "/agent-sessions/{id}/turns/{turn_id}",
    operation_id="postAgentSessionTurnResult",
)
async def post_turn_result(
    id: str,
    turn_id: str,
    body: AgentSessionTurnResult,
    session: Db,
    record: ToolsCaller,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    """The container's answer to a turn. A second post of the same turn changes nothing. A conversation's
    runner posts its turn's here with its turn token: the history, the ledger line at 0 and the end of the
    lease are booked once, under the row's lock; a second post is 409 `lease_lost`."""
    number = _own_turn(turn_id, authorization)
    if number is not None:
        await book_result(session, record, number, body)
        return {"status": "recorded", "turn_id": turn_id}
    if record.status != "open":
        raise _gone(record)
    recorded = await answer_turn(session, record, turn_id, body)
    return {"status": "recorded" if recorded else "already_recorded", "turn_id": turn_id}


@router.post(
    "/agent-sessions/{id}/turns/{turn_id}/deltas",
    response_model=AgentSessionTurnDeltasRecorded,
    operation_id="postAgentSessionTurnDeltas",
    responses={409: {"description": "`lease_lost` or `delta_out_of_order`"}},
)
async def post_turn_deltas(
    id: str,
    turn_id: str,
    body: AgentSessionTurnDeltas,
    session: Db,
    record: ToolsCaller,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentSessionTurnDeltasRecorded:
    """The answer of a runner's turn as it comes (S89-37): numbered per turn, each number journaled once,
    followed by the person's request as a turn the gateway streams, pruned at the result. A pod's token is
    refused: only the runner of a conversation's turn streams one."""
    number = _own_turn(turn_id, authorization)
    if number is None:
        raise forbidden("only a conversation's turn token streams a turn")
    return AgentSessionTurnDeltasRecorded(last_n=await record_deltas(session, record, number, body.chunks))


@router.get(
    "/agent-sessions/{id}/socket/next",
    response_model=AgentSessionSocketNext,
    operation_id="nextAgentSessionSocketFrames",
    responses={410: {"description": "the session ended"}},
)
async def get_socket_frames(
    id: str,
    session: Db,
    record: SessionPod,
    after: Annotated[int, Query(ge=0)] = 0,
    wait: Annotated[float, Query(ge=0, le=MAX_WAIT_S)] = 0.0,
) -> AgentSessionSocketNext:
    """The caller's frames after the journal's `after`; with `wait`, up to that many seconds for one."""
    if record.status != "open":
        raise _gone(record)
    await session.commit()  # as `turns/next`: nothing is held while it waits
    deadline = time.monotonic() + wait
    while True:
        async with session_scope(orgs=ALL_ORGS) as db:
            current = await db.get(AgentSessionRecord, id)
            if current is None:
                raise not_found("Agent session", id)
            if current.status != "open":
                raise _gone(current)
            found = await socket_frames(db, current, after)
        if found.frames or time.monotonic() >= deadline:
            return found
        await asyncio.sleep(POLL_S)


@router.post(
    "/agent-sessions/{id}/socket/out",
    response_model=AgentSessionSocketRecorded,
    operation_id="postAgentSessionSocketFrames",
    responses={409: {"description": "a frame out of order"}, 410: {"description": "the session ended"}},
)
async def post_socket_frames(
    id: str, body: AgentSessionSocketOut, session: Db, record: SessionPod
) -> AgentSessionSocketRecorded:
    """The container's frames, numbered by the pod: each number is journaled once."""
    if record.status != "open":
        raise _gone(record)
    await session.commit()  # the caller's handler journals too: a short transaction, tried again

    async def act(db: AsyncSession, current: AgentSessionRecord) -> int:
        return await record_out(db, current, body)

    return AgentSessionSocketRecorded(out_n=int(await write(id, act, orgs=ALL_ORGS) or 0))


@router.get(
    "/agent-sessions/{id}/tools",
    response_model=AgentSessionTools,
    operation_id="listAgentSessionTools",
)
async def list_session_tools(id: str, session: Db, record: ToolsCaller) -> AgentSessionTools:
    """The read tools the agent's `mcp_servers` grant in the project, as MCP announces them."""
    project = await _project(session, record)
    toolset = await _toolset(session, record, project)
    return AgentSessionTools(tools=guard_of(record).document(toolset.announcements()))


@router.post(
    "/agent-sessions/{id}/tools/{name}",
    response_model=AgentSessionToolAnswer,
    operation_id="callAgentSessionTool",
)
async def call_tool(
    id: str,
    name: str,
    body: AgentSessionToolCall,
    session: Db,
    record: ToolsCaller,
    authorization: Annotated[str | None, Header()] = None,
) -> AgentSessionToolAnswer:
    """One of the container's tool calls, through the courtier: a tool the session is not granted
    is answered 404, as one that does not exist. The answer says what a run's call says beside its
    result (#1349): the status the call ended with, the calls left, the injection guard's flags."""
    if record.status != "open":
        raise _gone(record)
    project = await _project(session, record)
    toolset = await _toolset(session, record, project)
    if not toolset.serves(name):
        raise not_found("Tool of the session", name)
    # The connector is awaited with no connection of this request held (#1376): the broker commits
    # what was read above before the call leaves, and the call is booked after it, in a transaction
    # of its own under the token's scope (`answer_session_tool`).
    allow_release_during_calls(session)
    turn = _turn_of(authorization)

    async def answered() -> Any:
        return await toolset.answer(
            session,
            record,
            project,
            name,
            body.arguments,
            still_speaks=None if turn is None else _turn_still_speaks(record, turn),
        )

    guard = guard_of(record)
    answer = (
        await answered()
        if turn is None
        else await shown_call(session, record, turn, toolset, name, body.arguments, answered)
    )
    return AgentSessionToolAnswer(
        text=guard.text(answer.text),
        status_code=answer.status_code,
        remaining=answer.remaining,
        suspicions=answer.suspicions,
    )
