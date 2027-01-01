# SPDX-License-Identifier: Apache-2.0
"""What a person of an app does: `decideInApp`, `startFromApp`, `uploadToApp` (S112-26)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Header, Request

from ...app_sessions import AppCtx
from ...config import get_settings
from ...deps import Db
from ...schemas.app_gestures import AppDecision, AppDecisionReceipt, AppStart, AppStarted, AppUpload
from ...services.apps import gestures, requests, uploads

router = APIRouter(tags=["apps"])

_Key = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=100)]
#: The body is read by hand, in memory (see `services/apps/uploads.py`).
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


@router.post(
    "/me/apps/{org}/{app}/items/{item}/decisions",
    operation_id="decideInApp",
    status_code=202,
    response_model=AppDecisionReceipt,
)
async def decide_in_app(item: str, body: AppDecision, ctx: AppCtx, session: Db, key: _Key) -> dict[str, Any]:
    said = {"operation": "decideInApp", "item": item, "body": body.model_dump(mode="json")}
    return await requests.once(
        session,
        ctx,
        key,
        said,
        lambda: gestures.decide(session, ctx, item, body, settings=get_settings()),
    )


@router.post(
    "/me/apps/{org}/{app}/starts", operation_id="startFromApp", status_code=201, response_model=AppStarted
)
async def start_from_app(body: AppStart, ctx: AppCtx, session: Db, key: _Key) -> dict[str, Any]:
    said = {"operation": "startFromApp", "body": body.model_dump(mode="json")}
    return await requests.once(session, ctx, key, said, lambda: gestures.start(session, ctx, body))


@router.post(
    "/me/apps/{org}/{app}/uploads",
    operation_id="uploadToApp",
    status_code=201,
    response_model=AppUpload,
    openapi_extra=_BODY,
)
async def upload_to_app(request: Request, ctx: AppCtx, session: Db) -> AppUpload:
    data, name = await uploads.read_file(request)
    row = await uploads.keep(session, ctx, data, name)
    return AppUpload(
        id=row.id,
        name=row.name,
        media_type=uploads.media_type_of(row),
        bytes=row.bytes,
        expires_at=row.expires_at,
    )
