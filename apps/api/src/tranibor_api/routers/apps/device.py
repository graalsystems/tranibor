# SPDX-License-Identifier: Apache-2.0
"""A person's phone: `registerMyAppDevice` and `reportPhoneEvents` (S112-51), `claimPhoneMessages` and
`reportPhoneMessage` (S112-52)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, Response
from tranibor_core.domain import aware

from ...app_sessions import AppCtx
from ...deps import Config, Db
from ...schemas.app_devices import (
    AppDevice,
    AppDeviceUpdate,
    AppPhoneEventReceipts,
    AppPhoneEvents,
    AppPhoneMessage,
    AppPhoneMessageReport,
    AppPhoneMessages,
)
from ...services.apps import devices, outbox, phone_events

router = APIRouter(tags=["apps"])

#: Read to tell a bearer from a cookie; the session itself is checked by `AppCtx`.
_Authorization = Annotated[str | None, Header(alias="Authorization", include_in_schema=False)]


@router.put("/me/apps/{org}/{app}/device", operation_id="registerMyAppDevice", response_model=AppDevice)
async def register_my_app_device(
    body: AppDeviceUpdate, ctx: AppCtx, session: Db, authorization: _Authorization = None
) -> AppDevice:
    sid = devices.require_phone(ctx, authorization)
    device, asked = await devices.register(session, ctx, sid, body)
    return AppDevice(
        id=device.id,
        name=device.name,
        messages=device.messages,
        missed_calls=device.missed_calls,
        sends=device.sends,
        asked=asked,
    )


@router.post(
    "/me/apps/{org}/{app}/device/events",
    operation_id="reportPhoneEvents",
    response_model=AppPhoneEventReceipts,
)
async def report_phone_events(
    body: AppPhoneEvents, ctx: AppCtx, session: Db, settings: Config, authorization: _Authorization = None
) -> AppPhoneEventReceipts:
    sid = devices.require_phone(ctx, authorization)
    return AppPhoneEventReceipts(items=await phone_events.report(session, ctx, sid, body.events, settings))


@router.post(
    "/me/apps/{org}/{app}/device/outbox/claims",
    operation_id="claimPhoneMessages",
    response_model=AppPhoneMessages,
)
async def claim_phone_messages(
    ctx: AppCtx, session: Db, authorization: _Authorization = None
) -> AppPhoneMessages:
    sid = devices.require_phone(ctx, authorization)
    rows = await outbox.claim(session, ctx, sid)
    return AppPhoneMessages(
        items=[
            AppPhoneMessage(id=row.id, to=row.to, text=row.text, lease_until=aware(row.lease_until))
            for row in rows
        ]
    )


@router.post(
    "/me/apps/{org}/{app}/device/outbox/{message}/report",
    operation_id="reportPhoneMessage",
    status_code=204,
)
async def report_phone_message(
    message: str,
    body: AppPhoneMessageReport,
    ctx: AppCtx,
    session: Db,
    authorization: _Authorization = None,
) -> Response:
    sid = devices.require_phone(ctx, authorization)
    detail = body.detail.replace("\x00", "") if body.detail else None
    await outbox.report(session, ctx, sid, message, outcome=body.outcome, detail=detail)
    return Response(status_code=204)
