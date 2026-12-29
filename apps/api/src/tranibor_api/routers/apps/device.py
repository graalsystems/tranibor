# SPDX-License-Identifier: Apache-2.0
"""A person's phone: `registerMyAppDevice` and `reportPhoneEvents` (S112-51), `claimPhoneMessages` and
`reportPhoneMessage` (S112-52)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header

from ...app_sessions import AppCtx
from ...deps import Config, Db
from ...schemas.app_devices import AppDevice, AppDeviceUpdate, AppPhoneEventReceipts, AppPhoneEvents
from ...services.apps import devices, phone_events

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
