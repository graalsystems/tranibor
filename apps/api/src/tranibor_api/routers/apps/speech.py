# SPDX-License-Identifier: Apache-2.0
"""A dictated note: `transcribeInApp` (S112-33)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from ...app_sessions import AppCtx
from ...deps import Db
from ...services.apps import speech

router = APIRouter(tags=["apps"])

#: The body is read by hand, in memory: a declared `UploadFile` would go to disk past 1 MiB.
_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


class AppTranscription(BaseModel):
    text: str
    language: str | None = None


@router.post(
    "/me/apps/{org}/{app}/transcriptions",
    response_model=AppTranscription,
    operation_id="transcribeInApp",
    openapi_extra=_BODY,
)
async def transcribe_in_app(request: Request, ctx: AppCtx, session: Db) -> AppTranscription:
    """The words of a recording of five minutes at most. The recording is not kept."""
    speech.admit(ctx.principal.user_id)
    said = await speech.transcribe(session, ctx, await speech.read_recording(request))
    return AppTranscription(text=said.text, language=said.language)
