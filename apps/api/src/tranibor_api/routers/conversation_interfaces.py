# SPDX-License-Identifier: Apache-2.0
"""An MCP server's own interface, shown in a discussion for a call of its turn (ADR 0353).

Only the discussion's owner, from their browser session: anyone else is answered 404, a token 403."""

from __future__ import annotations

from fastapi import APIRouter, Request

from ..deps import Config, Db, Me
from ..origin_guard import console_of
from ..schemas.conversation_interfaces import (
    ConversationInterfaceAnswer,
    ConversationInterfaceCall,
    ConversationInterfaceOpened,
)
from ..services import conversation_interfaces as service
from ..services.assistant_conversations import require_audience
from ..services.conversation_actions import to_dto
from ..services.my_conversations import mine

router = APIRouter(tags=["agents"])


@router.post(
    "/me/conversations/{conversation_id}/interfaces/{interface_id}/open",
    response_model=ConversationInterfaceOpened,
    operation_id="openMyConversationInterface",
)
async def open_interface(
    conversation_id: str, interface_id: str, request: Request, session: Db, principal: Me, settings: Config
) -> ConversationInterfaceOpened:
    record = await mine(session, principal, conversation_id)
    await require_audience(session, principal, record)
    opened = await service.open_interface(
        session, principal, record, interface_id, console=await console_of(request, settings)
    )
    return ConversationInterfaceOpened(
        url=opened.url,
        expires_at=opened.expires_at,
        tool=opened.tool,
        arguments=opened.arguments,
        result=opened.result,
        missing_domains=list(opened.missing_domains),
        open_domains=list(opened.open_domains),
        border=opened.border,
    )


@router.post(
    "/me/conversations/{conversation_id}/interfaces/{interface_id}/calls",
    response_model=ConversationInterfaceAnswer,
    operation_id="callFromMyConversationInterface",
)
async def call_from_interface(
    conversation_id: str, interface_id: str, body: ConversationInterfaceCall, session: Db, principal: Me
) -> ConversationInterfaceAnswer:
    record = await mine(session, principal, conversation_id)
    await require_audience(session, principal, record)
    answer = await service.answer_call(session, principal, record, interface_id, body.name, body.arguments)
    return ConversationInterfaceAnswer(
        result=answer.result, action=to_dto(answer.action) if answer.action is not None else None
    )
