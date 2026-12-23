# SPDX-License-Identifier: Apache-2.0
"""The caller's assistants and the opening of their conversations (S63-15, ADR 0133 point 5).

`GET /me/assistants` lists the installations whose audience holds the caller; `POST
/me/assistants/{org}/{slug}/conversations` opens a conversation of a `ready` one in the caller's personal
space. Anyone outside the audience is answered 404 on both: the assistant does not exist for them.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Response, status

from ..deps import Db, Me
from ..schemas.agent_sessions import Conversation
from ..schemas.assistants import SLUG, AssistantConversationOpen, MyAssistantList, MyConversationOpen
from ..services.assistant_conversations import my_assistants, open_assistant_conversation
from ..services.assistant_resolution import open_about
from ..services.conversation_assistant import with_assistant
from ..services.conversation_models import choose
from ..services.conversations import conversation_of

router = APIRouter(tags=["agents"])

Slug = Annotated[str, Path(pattern=SLUG)]


@router.get("/me/assistants", response_model=MyAssistantList, operation_id="listMyAssistants")
async def list_my_assistants(session: Db, principal: Me) -> MyAssistantList:
    return MyAssistantList(items=await my_assistants(session, principal))


@router.post(
    "/me/assistants/{org}/{slug}/conversations",
    response_model=Conversation,
    status_code=status.HTTP_201_CREATED,
    operation_id="openMyAssistantConversation",
)
async def open_my_assistant_conversation(
    org: str, slug: Slug, body: AssistantConversationOpen, session: Db, principal: Me
) -> Conversation:
    record = await open_assistant_conversation(session, principal, org, slug, body.context, body.scope)
    return (await with_assistant(session, principal, [record], [conversation_of(record)]))[0]


@router.post(
    "/me/conversations",
    response_model=Conversation,
    status_code=status.HTTP_201_CREATED,
    operation_id="openMyConversation",
    responses={
        200: {
            "model": Conversation,
            "description": "The latest open discussion, reused (`reuse: latest_open`)",
        },
        409: {"description": "`no_assistant_available`: no ready assistant in the person's audience"},
        422: {"description": "`model_not_choosable`: the organisation or the rules do not allow `model`"},
    },
)
async def open_my_conversation(
    body: MyConversationOpen, response: Response, session: Db, principal: Me
) -> Conversation:
    """A discussion about something; the assistant is resolved by the platform (ADR 0236)."""
    record, reused = await open_about(session, principal, body.org, body.about, body.reuse)
    if "model" in body.model_fields_set:  # S63-92: the discussion's model, on the one opened or reused;
        await choose(
            session, principal, record, body.model
        )  # `null` goes back to the version's, as `PATCH` does
    if reused:
        response.status_code = status.HTTP_200_OK
    return (await with_assistant(session, principal, [record], [conversation_of(record)]))[0]
