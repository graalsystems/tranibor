# SPDX-License-Identifier: Apache-2.0
"""The caller's durable conversations (S63-04, ADR 0134 §5): list, read, delete, and talk.

A conversation is its opener's alone: anyone else, and anyone who left its organisation, is answered 404,
and on PostgreSQL a restrictive row-level policy says the same to the database. A conversation is opened
by the service `open_conversation` (the route that opens an assistant's comes with the installations);
a turn is `POST …/messages`, answered whole or as server-sent events (one delta per chunk the model streams).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Header, Query, Response, status
from sqlalchemy import case, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer
from tranibor_core import utcnow
from tranibor_core.domain import aware

from ..audit import record as audit
from ..db.models import AgentSessionRecord, ConversationAction, Organization
from ..db.session import release_connection
from ..decision_session import require_person_session
from ..deps import Db, Me, Pagination
from ..errors import ApiError, conflict, not_found, unprocessable
from ..keyset import keyset_page
from ..schemas.agent_sessions import (
    AgentResponse,
    Conversation,
    ConversationExtend,
    ConversationFeedbackCreate,
    ConversationFeedbackDto,
    ConversationMessageCreate,
    ConversationModelList,
    ConversationPage,
    ConversationSourceList,
    ConversationSummary,
    ConversationUpdate,
)
from ..services import turn_drain
from ..services.ask_sources import is_house, person_sources
from ..services.assistant_conversations import conversation_budget, extend_conversation, require_audience
from ..services.conversation_actions import awaits_the_person
from ..services.conversation_assistant import with_assistant
from ..services.conversation_feedback import feedback_dto, give_feedback
from ..services.conversation_follow import append_notes
from ..services.conversation_models import choosable, choose
from ..services.conversation_scope import scope_filter
from ..services.conversation_search import matching
from ..services.conversation_signals import with_signals
from ..services.conversation_skills import note_caller
from ..services.conversation_steps import attach_to_messages
from ..services.conversation_turns import cancel_turn, refuse_if_not_allowed, refuse_if_nothing_to_replace
from ..services.conversations import (
    conversation_of,
    converse,
    delete_conversation,
    summary_of,
)
from ..services.discussion_files import (
    attachment_note,
    own_ready_ids,
    replaced_file_ids,
    with_attachments,
    without_trailing_note,
)
from ..services.discussion_images import image_ids, reads_images, refused_without_vision
from ..services.discussion_mentions import mark_discussion, mention_note, turn_mentions
from ..services.my_conversations import mine
from ..services.organisations import organisation_by_slug
from ..services.runner_turns import by_a_runner
from ..services.turn_follow import (
    TurnRun,
    follow_runner_turn,
    is_running,
    position_after,
    run_of,
    start_turn,
)
from ..services.usage_activity import person_door
from ..sse import EventStream

router = APIRouter(tags=["agents"])


@router.get("/me/conversations", response_model=ConversationPage, operation_id="listMyConversations")
async def list_my_conversations(
    session: Db,
    principal: Me,
    page: Pagination,
    scope_kind: Annotated[Literal["organisation", "project", "work_item"] | None, Query()] = None,
    scope_ref: Annotated[str | None, Query(max_length=255)] = None,
    q: Annotated[
        str | None,
        Query(
            max_length=200,
            description="Words of the title, the person's questions or the answers (never tool output); "
            "every word must be found (S63-55)",
        ),
    ] = None,
    pinned: Annotated[
        bool | None, Query(description="Only the pinned ones (true) or only the others (false)")
    ] = None,
    needs_ok: Annotated[
        bool | None, Query(description="Only those with an action waiting for the person's Confirm or Cancel")
    ] = None,
) -> ConversationPage:
    """The caller's conversations, the pinned ones first, then newest first; `scope_kind` and `scope_ref`
    keep those about one thing (a project's id or slug, a work item's id or key, looked up in the caller's
    organisations; ADR 0230: this is the `about` filter); `q` searches, `pinned` and `needs_ok` filter
    (S63-55)."""
    wanted = [AgentSessionRecord.scope_kind == scope_kind] if scope_kind else []
    if scope_ref:
        wanted.append(await scope_filter(session, principal, scope_kind, scope_ref))
    if q and q.strip():
        wanted.append(matching(q))
    if pinned is not None:
        wanted.append(AgentSessionRecord.pinned.is_(pinned))
    if needs_ok is not None:
        waiting = exists().where(
            ConversationAction.conversation_id == AgentSessionRecord.id,
            awaits_the_person(),
        )
        wanted.append(waiting if needs_ok else ~waiting)
    last_active = func.coalesce(AgentSessionRecord.last_activity_at, AgentSessionRecord.created_at)
    # Pinned ones first on every page, then the newest activity: the cursor carries both (S63-55).
    pinned_first = case((AgentSessionRecord.pinned.is_(True), 1), else_=0)
    window, meta = await keyset_page(
        session,
        (
            select(AgentSessionRecord)
            .join(Organization, Organization.id == AgentSessionRecord.org_id)
            .where(
                AgentSessionRecord.kind == "conversation",
                AgentSessionRecord.user_id == principal.user_id,
                Organization.slug.in_(list(principal.org_roles)),
                *wanted,
            )
            .options(
                defer(AgentSessionRecord.messages),
                defer(AgentSessionRecord.context),
                defer(AgentSessionRecord.stage_input),
                defer(AgentSessionRecord.search_text),
            )
        ),
        sort=pinned_first,
        then=[last_active],
        tiebreak=AgentSessionRecord.id,
        page=page,
        tiebreak_descending=False,
    )
    return ConversationPage(
        items=await with_assistant(session, principal, window, [summary_of(r) for r in window]),
        meta=meta,
    )


@router.get(
    "/me/conversations/models",
    response_model=ConversationModelList,
    operation_id="listMyConversationModels",
)
async def list_my_conversation_models(
    session: Db,
    principal: Me,
    org: Annotated[
        str | None, Query(max_length=100, description="The organisation; optional for a person of one")
    ] = None,
    conversation: Annotated[
        str | None,
        Query(
            max_length=36,
            description="A discussion of the caller's: its rules apply too, and `default` names what its "
            "assistant version calls when nothing is chosen",
        ),
    ] = None,
) -> ConversationModelList:
    """The models a discussion may be given (S63-92, ADR 0327): those the organisation allows an agent,
    chat models that call tools, each with a label, one line, a profile and what it can do (images, an
    effort). `default` is the model of the discussion's assistant version, or without a discussion that of
    the assistant Ask opens, when it can be resolved. Every member reads it."""
    record = await mine(session, principal, conversation) if conversation else None
    if record is not None:
        organisation = await session.get(Organization, record.org_id)
        assert organisation is not None  # `mine` answered 404 otherwise
    else:
        if org is None:
            if len(principal.org_roles) != 1:
                raise unprocessable("`org` is required: the person belongs to several organisations or none")
            org = next(iter(principal.org_roles))
        if org not in principal.org_roles:
            raise not_found("Organisation", org)
        organisation = await organisation_by_slug(session, org)
    return await choosable(session, organisation, record, principal=principal)


@router.get(
    "/me/conversations/sources",
    response_model=ConversationSourceList,
    operation_id="listMyConversationSources",
)
async def list_my_conversation_sources(
    session: Db,
    principal: Me,
    org: Annotated[
        str | None, Query(max_length=100, description="The organisation; optional for a person of one")
    ] = None,
    conversation: Annotated[
        str | None,
        Query(
            max_length=36,
            description="A discussion of the caller's: empty unless it runs the house assistant",
        ),
    ] = None,
) -> ConversationSourceList:
    """The MCP servers Ask may use for the caller (S63-118, ADR 0277) and where each stands: `ready`, or
    `connect`/`reconnect` with the URL to go to. Every member reads their own state; no token is drawn."""
    record = await mine(session, principal, conversation) if conversation else None
    if record is not None:
        organisation = await session.get(Organization, record.org_id)
        assert organisation is not None  # `mine` answered 404 otherwise
        if not await is_house(session, record):
            return ConversationSourceList(items=[])
    else:
        if org is None:
            if len(principal.org_roles) != 1:
                raise unprocessable("`org` is required: the person belongs to several organisations or none")
            org = next(iter(principal.org_roles))
        if org not in principal.org_roles:
            raise not_found("Organisation", org)
        organisation = await organisation_by_slug(session, org)
    return await person_sources(session, principal.user_id, organisation)


@router.get(
    "/me/conversations/{conversation_id}", response_model=Conversation, operation_id="getMyConversation"
)
async def get_my_conversation(conversation_id: str, session: Db, principal: Me) -> Conversation:
    record = await mine(session, principal, conversation_id)
    await append_notes(session, principal, record)
    conversation = conversation_of(record)
    await attach_to_messages(session, conversation, principal)
    conversation.budget = await conversation_budget(session, record)  # S102-28
    return (await with_assistant(session, principal, [record], [conversation]))[0]


@router.patch(
    "/me/conversations/{conversation_id}", response_model=Conversation, operation_id="updateMyConversation"
)
async def update_my_conversation(
    conversation_id: str, body: ConversationUpdate, session: Db, principal: Me
) -> Conversation:
    """Renames the caller's conversation or pins it (S63-55). Theirs alone: it moves nothing else, not even
    `last_activity_at`."""
    record = await mine(session, principal, conversation_id)
    if body.title is not None:
        title = " ".join(body.title.split())
        if not title:
            raise unprocessable("the title is empty")
        record.title = title
    if body.pinned is not None:
        record.pinned = body.pinned
    if "effort" in body.model_fields_set:
        record.effort = body.effort
    if "model" in body.model_fields_set:  # S63-92: from the next turn on; null: the version's
        await choose(session, principal, record, body.model)
    await session.flush()
    conversation = conversation_of(record)
    await attach_to_messages(session, conversation, principal)
    conversation.budget = await conversation_budget(session, record)  # the client replaces its copy with this
    return (await with_assistant(session, principal, [record], [conversation]))[0]


@router.post(
    "/me/conversations/{conversation_id}/extend",
    response_model=Conversation,
    operation_id="extendMyConversation",
)
async def extend_my_conversation(
    conversation_id: str, body: ConversationExtend, session: Db, principal: Me
) -> Conversation:
    """Adds one more of the installation's `per_conversation_usd` to the caller's discussion (S102-29); the
    person's month still binds. Sent twice with the same `seen_cap_usd`, it adds once."""
    record = await mine(session, principal, conversation_id)
    await extend_conversation(session, principal, record, body.seen_cap_usd)
    await session.flush()
    conversation = conversation_of(record)
    await attach_to_messages(session, conversation, principal)
    conversation.budget = await conversation_budget(session, record)
    return (await with_assistant(session, principal, [record], [conversation]))[0]


@router.delete(
    "/me/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteMyConversation",
)
async def delete_my_conversation(conversation_id: str, session: Db, principal: Me) -> Response:
    record = await mine(session, principal, conversation_id)
    org_id, installation = record.org_id, record.installation_id
    await delete_conversation(session, record, principal)
    # The person's gesture: retention and erasure call the service, and write their own rows.
    await audit(
        session,
        principal,
        "conversation.delete",
        org_id=org_id,
        target_type="conversation",
        target_id=conversation_id,
        installation=installation,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/me/conversations/{conversation_id}/messages",
    response_model=AgentResponse,
    operation_id="sendMyConversationMessage",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def send_my_conversation_message(
    conversation_id: str, body: ConversationMessageCreate, session: Db, principal: Me
) -> Any:
    turn_drain.refuse_if_draining()  # before anything is written for a turn that would not run
    record = await mine(session, principal, conversation_id)
    if body.usage_ack is not None:  # ADR 0406 §3: a program never goes on for the person
        require_person_session(principal, "going on past a usage rule")
    ack = body.usage_ack.ack if body.usage_ack else None
    why = body.usage_ack.reason if body.usage_ack else None
    # The audience is read again at every turn (S63-15): leaving the group cuts the next one.
    await require_audience(session, principal, record)
    attached = await own_ready_ids(session, conversation_id, body.files or [])
    note_caller(record, principal)  # S109: a message sent through an embed uses no skill and opens no object
    # S63-170: what the message names, read as the person; refused before anything is written.
    mentions = await turn_mentions(session, principal, record, body)
    said = body.input
    if body.replace_last:  # S63-169: Retry and Edit keep the files of the message they replace
        said = without_trailing_note(said)
        if body.files is None:
            attached = await replaced_file_ids(session, conversation_id, record.messages or [])
    # S63-93: the images go to the model with the message.
    images = await image_ids(session, conversation_id, attached)
    chosen = "model" in body.model_fields_set
    if chosen:  # S63-92: from this turn on, and kept; refused before anything
        await choose(session, principal, record, body.model)
    # The model this turn calls, the one just chosen included, must read the images; refused, nothing is kept.
    # ADR 0389: the discussion's own model; a turn with images is never moved to one that cannot read them.
    own = record.reduced_from or record.model
    if images and not await reads_images(session, record.org_id, own):
        raise refused_without_vision(own)  # said before the turn: nothing is reserved, nothing spent
    if chosen:
        await release_connection(session)
    if body.effort is not None:  # ADR 0255: from this turn on, and kept
        record.effort = body.effort
        # A plain commit would end the transaction that carries the RLS scope: the turn would then
        # find no project on PostgreSQL. `release_connection` commits and keeps the scope.
        await release_connection(session)
    # S63-69: the turn is told the attached files' names, titles and outlines, never their bytes.
    text = with_attachments(said, await attachment_note(session, conversation_id, attached))
    text = with_attachments(text, mention_note(mentions))
    named = [one.stored() for one in mentions]
    mark_discussion(record, mentions)  # a restricted work item named marks the discussion, as read
    if body.replace_last:
        if is_running(conversation_id):
            raise conflict(
                f"a turn of conversation {conversation_id} is already running", extra={"code": "turn_running"}
            )
        refuse_if_nothing_to_replace(record)  # the cut itself is made by the turn, once it is admitted
    if not body.stream and not body.detach:
        answer = await converse(
            session,
            record,
            text,
            replace_last=body.replace_last,
            images=images,
            mentions=named,
            usage_ack=ack,
            usage_reason=why,
        )
        return await with_signals(session, answer)
    # What a turn refuses first is refused before anything starts (409, not an event).
    refuse_if_not_allowed(record)
    if is_running(conversation_id):
        raise conflict(
            f"a turn of conversation {conversation_id} is already running", extra={"code": "turn_running"}
        )
    await release_connection(session)  # the turn reads the conversation from a session of its own
    run = start_turn(
        principal,
        conversation_id,
        text,
        body.events,
        images,
        replace_last=body.replace_last,
        mentions=named,
        usage_ack=ack,
        usage_reason=why,
        door=person_door(session, principal.user_id),
    )
    if body.stream:
        return EventStream(_sent(run, detach=body.detach))
    return await _answered(run)


async def _answered(run: TurnRun) -> AgentResponse:
    """The whole answer of a detached turn, for a client that stayed: what the stream's last event carries.
    The turn is shielded: a client that left does not stop it."""
    assert run.task is not None
    await asyncio.shield(asyncio.wait({run.task}))
    name, data = run.events[-1]
    if name == "error":
        detail = json.loads(data)
        raise ApiError(
            int(detail["status"]),
            "Turn refused",
            str(detail["detail"]),
            extra={key: detail[key] for key in ("code", "cap", "usage") if detail.get(key)} or None,
        )
    return AgentResponse.model_validate_json(data)


async def _sent(run: TurnRun, *, detach: bool) -> AsyncIterator[dict[str, str]]:
    """The turn the sender asked to stream. When the client leaves, the turn is cancelled, settled and
    booked, unless it was `detach`ed: then it runs on and is booked once, when it ends."""
    try:
        async for event in run.follow():
            yield event
    finally:
        # The turn may not have registered yet (it is cancellable once `converse` runs): then the task is.
        if not detach and not run.finished and not await cancel_turn(run.conversation_id) and run.task:
            run.task.cancel()
        if run.task is not None and not detach:
            await asyncio.gather(run.task, return_exceptions=True)


@router.get(
    "/me/conversations/{conversation_id}/events",
    operation_id="followMyConversationTurn",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def follow_my_conversation_turn(
    conversation_id: str,
    session: Db,
    principal: Me,
    after_seq: Annotated[int | None, Query(ge=0)] = None,
    last_event_id: Annotated[str | None, Header()] = None,
) -> Any:
    record = await mine(session, principal, conversation_id)
    run = run_of(conversation_id)
    after = position_after(last_event_id, after_seq)
    if run is not None:
        return EventStream(run.follow(after))
    lease = aware(record.turn_lease_until)
    if lease is not None and lease > utcnow() and by_a_runner(record):
        # The runner's deltas are journaled while its turn runs: any replica follows it from there (S89-37).
        return EventStream(follow_runner_turn(conversation_id, after))
    if lease is not None and lease > utcnow():
        raise conflict(
            f"the turn of conversation {conversation_id} runs on another replica: not followable here",
            extra={"code": "turn_on_another_replica"},
        )
    return EventStream(_settled(await _latest_answer(session, record), after))


async def _latest_answer(session: AsyncSession, record: AgentSessionRecord) -> AgentResponse:
    """The latest turn as it ended, for a conversation with no turn in flight here: its last answer and
    the signals of the turn (the deltas were not journaled, so the answer comes whole)."""
    said = next(
        (
            str(m["content"])
            for m in reversed(record.messages or [])
            if m.get("role") == "assistant" and m.get("content")
        ),
        "",
    )
    answer = AgentResponse(
        id=f"resp_{uuid4().hex}", session_id=record.id, status="completed", output_text=said
    )
    return await with_signals(session, answer)


async def _settled(answer: AgentResponse, after: int) -> AsyncIterator[dict[str, str]]:
    created = AgentResponse(id=answer.id, session_id=answer.session_id, status="completed")
    events = [
        ("response.created", created.model_dump_json()),
        ("response.completed", answer.model_dump_json()),
    ]
    for position, (name, data) in enumerate(events, start=1):
        if position > after:
            yield {"id": str(position), "event": name, "data": data}


@router.post(
    "/me/conversations/{conversation_id}/cancel",
    response_model=ConversationSummary,
    operation_id="cancelMyConversationTurn",
)
async def cancel_my_conversation_turn(
    conversation_id: str, session: Db, principal: Me
) -> ConversationSummary:
    record = await mine(session, principal, conversation_id)
    if not await cancel_turn(conversation_id, session):
        raise conflict(f"no turn of conversation {conversation_id} is running")
    await session.refresh(record)
    await audit(
        session,
        principal,
        "conversation.stop",
        org_id=record.org_id,
        target_type="conversation",
        target_id=record.id,
    )
    return (await with_assistant(session, principal, [record], [summary_of(record)]))[0]


@router.post(
    "/me/conversations/{conversation_id}/feedback",
    response_model=ConversationFeedbackDto,
    operation_id="giveMyConversationFeedback",
)
async def give_my_conversation_feedback(
    conversation_id: str, body: ConversationFeedbackCreate, session: Db, principal: Me
) -> ConversationFeedbackDto:
    """A thumb up or down on one answer of the caller's own conversation (S63-54): the same thumb as
    `POST /orgs/{org}/agent-sessions/{id}/feedback`, which answers 404 for a conversation. `response` is
    `messages[].response` of `GET /me/conversations/{id}`; absent, the latest answer."""
    return feedback_dto(await give_feedback(session, await mine(session, principal, conversation_id), body))
