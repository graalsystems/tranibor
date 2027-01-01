# SPDX-License-Identifier: Apache-2.0
"""The assistant in an app: `startAppConversation`, `readAppConversation`, `sendAppMessage` (S112-46)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ...app_sessions import AppCtx
from ...deps import Db
from ...schemas.app_conversations import AppConversation, AppConversationStart, AppMessage
from ...services.apps import conversations

router = APIRouter(tags=["apps"])

_AT = "/me/apps/{org}/{app}/conversations"


@router.post(_AT, operation_id="startAppConversation", response_model=AppConversation, status_code=201)
async def start_conversation(body: AppConversationStart, ctx: AppCtx, session: Db) -> Any:
    record = await conversations.open_app_conversation(session, ctx, body.screen, body.block)
    return await conversations.read(session, ctx, record.id)


@router.get(f"{_AT}/{{id}}", operation_id="readAppConversation", response_model=AppConversation)
async def read_conversation(id: str, ctx: AppCtx, session: Db) -> Any:
    return await conversations.read(session, ctx, id)


@router.post(
    f"{_AT}/{{id}}/messages",
    operation_id="sendAppMessage",
    response_model=AppConversation,
    status_code=202,
)
async def send_message(id: str, body: AppMessage, ctx: AppCtx, session: Db) -> Any:
    await conversations.send(session, ctx, id, body.text)
    return await conversations.read(session, ctx, id)
