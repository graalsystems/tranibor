# SPDX-License-Identifier: Apache-2.0
"""What tells an open app that something changed: `streamAppEvents` and the three operations of
`/me/apps/{org}/{app}/push-subscriptions` (S112-27)."""

from __future__ import annotations

from fastapi import APIRouter, Response, status
from fastapi.responses import StreamingResponse
from tranibor_core.plugins import app_cards

from ...app_sessions import AppContext, AppCtx
from ...config import get_settings, vapid_public_key
from ...deps import Db
from ...errors import forbidden
from ...schemas.push import AppPushSubscriptions, PushSubscriptionCreate, PushSubscriptionDevice
from ...services.apps import cards, signals
from ...sse import EventStream
from ..push_subscriptions import delete_device, list_devices, register_device

router = APIRouter(tags=["apps"])
_SUBSCRIPTIONS = "/me/apps/{org}/{app}/push-subscriptions"


@router.get(
    "/me/apps/{org}/{app}/events/stream",
    operation_id="streamAppEvents",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def stream_app_events(ctx: AppCtx, session: Db) -> EventStream:
    """`changed` when something of the installation's project moved. The request's session ends before the
    stream starts: the stream opens its own, briefly, when it needs one."""
    found = await cards.reading(ctx, session)
    screens = [str(screen["id"]) for screen in app_cards.screens_of(found.app, ctx.role)]
    return EventStream(signals.changes(ctx, screens), ping=signals.PING_EVERY_S)


def _session_of(ctx: AppContext) -> str:
    """The session a device is registered from: ending it forgets the device."""
    if not ctx.principal.session_id:
        raise forbidden("notices are turned on from a session: sign in again")
    return ctx.principal.session_id


@router.get(_SUBSCRIPTIONS, operation_id="listMyAppPushSubscriptions", response_model=AppPushSubscriptions)
async def list_my_app_push_subscriptions(ctx: AppCtx, session: Db) -> AppPushSubscriptions:
    key = get_settings().web_push_vapid_private_key
    return AppPushSubscriptions(
        public_key=vapid_public_key(key) if key else None,
        items=await list_devices(session, ctx.principal, installation_id=ctx.installation.id),
    )


@router.post(
    _SUBSCRIPTIONS,
    operation_id="registerMyAppPushSubscription",
    response_model=PushSubscriptionDevice,
    status_code=status.HTTP_201_CREATED,
)
async def register_my_app_push_subscription(
    body: PushSubscriptionCreate, response: Response, ctx: AppCtx, session: Db
) -> PushSubscriptionDevice:
    return await register_device(
        session, ctx.principal, _session_of(ctx), body, response, installation_id=ctx.installation.id
    )


@router.delete(
    _SUBSCRIPTIONS + "/{id}",
    operation_id="deleteMyAppPushSubscription",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_my_app_push_subscription(id: str, ctx: AppCtx, session: Db) -> Response:
    await delete_device(session, ctx.principal, id, installation_id=ctx.installation.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
