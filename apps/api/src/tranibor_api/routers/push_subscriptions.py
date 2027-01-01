# SPDX-License-Identifier: Apache-2.0
"""The caller's devices for Web Push (S89-45, ADR 0194 §1): the installation's public key, and the browser's
`PushSubscription` registered, listed, tested and ended.

Only the person's own session registers a device: the console's cookie or a developer surface's session (the
Android app's device flow). An API token, a machine account, a run token, an outpost and an embedded frame are
refused. No route returns an endpoint's path or a key after creation.
"""

from __future__ import annotations

import hashlib
from datetime import timedelta
from urllib.parse import urlsplit

from fastapi import APIRouter, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.notify.web_push import endpoint_problem, public_addresses, valid_subscription_keys
from tranibor_core import utcnow

from ..audit import record
from ..config import get_settings
from ..db.models import PushSubscription
from ..db.session import in_platform_scope
from ..deps import Db, Me
from ..errors import ApiError, conflict, forbidden, not_found, unprocessable
from ..rbac import Principal
from ..schemas.push import (
    PushSubscriptionCreate,
    PushSubscriptionDevice,
    PushSubscriptionList,
    VapidPublicKey,
)
from ..services import web_push as service
from ..services.web_fetch import get_resolver

router = APIRouter(tags=["session"])

#: Ten devices per person at most (ADR 0194 §1).
MAX_SUBSCRIPTIONS = 10
OFF = "web_push_off"


def _person_session(principal: Principal) -> str:
    """The id of the person's own session; 403 for any other credential."""
    if (
        principal.credential not in ("cookie", "surface")
        or not principal.session_id
        or principal.kind != "user"
    ):
        raise forbidden(
            "Web Push is registered from a person's own session, not with a token, a run or a frame"
        )
    return principal.session_id


def _off() -> ApiError:
    error = conflict("Web Push is off on this installation", extra={"code": OFF})
    error.errors = [{"code": OFF, "msg": "Web Push is off on this installation"}]
    return error


def _dto(row: PushSubscription, current: str | None) -> PushSubscriptionDevice:
    return PushSubscriptionDevice(
        id=row.id,
        device_name=row.device_name,
        host=row.host,
        kinds=list(row.kinds or []),
        created_at=row.created_at,
        confirmed_at=row.confirmed_at,
        last_success_at=row.last_success_at,
        last_failure_at=row.last_failure_at,
        last_failure=row.last_failure,
        current=row.session_id is not None and row.session_id == current,
    )


@router.get("/push/vapid-public-key", response_model=VapidPublicKey, operation_id="getVapidPublicKey")
async def vapid_public_key(principal: Me) -> VapidPublicKey:
    """The installation's `applicationServerKey`; 404 `web_push_off` without a key."""
    from ..config import vapid_public_key as derive

    _person_session(principal)
    key = get_settings().web_push_vapid_private_key
    if not key:
        error = not_found("Web Push", "vapid key")
        error.errors = [{"code": OFF, "msg": "Web Push is off on this installation"}]
        error.extra = {"code": OFF}
        raise error
    return VapidPublicKey(key=derive(key))


@router.get(
    "/me/push-subscriptions", response_model=PushSubscriptionList, operation_id="listMyPushSubscriptions"
)
async def list_my_push_subscriptions(session: Db, principal: Me) -> PushSubscriptionList:
    _person_session(principal)
    return PushSubscriptionList(items=await list_devices(session, principal, installation_id=None))


@router.post(
    "/me/push-subscriptions",
    response_model=PushSubscriptionDevice,
    status_code=status.HTTP_201_CREATED,
    operation_id="registerMyPushSubscription",
)
async def register_my_push_subscription(
    body: PushSubscriptionCreate, response: Response, session: Db, principal: Me
) -> PushSubscriptionDevice:
    """Create the device, or confirm it when the same endpoint is posted again (200)."""
    sid = _person_session(principal)
    return await register_device(session, principal, sid, body, response, installation_id=None)


async def list_devices(
    session: AsyncSession, principal: Principal, *, installation_id: str | None
) -> list[PushSubscriptionDevice]:
    """The person's devices of one place: an app's installation, or the console (`None`). Each place lists,
    changes and counts its own only (S112-27)."""
    rows = (
        (
            await session.execute(
                select(PushSubscription)
                .where(
                    PushSubscription.user_id == principal.user_id,
                    PushSubscription.installation_id == installation_id,  # `None` reads as `IS NULL`
                )
                .order_by(PushSubscription.created_at, PushSubscription.id)
            )
        )
        .scalars()
        .all()
    )
    return [_dto(row, principal.session_id) for row in rows]


def _in_use() -> ApiError:
    """The endpoint is registered somewhere this request may not change it: elsewhere in the person's own
    devices, or in another app, which an app's session does not see."""
    return conflict(
        "this endpoint is already registered elsewhere: remove it there first",
        extra={"code": "endpoint_in_use"},
    )


async def _accepted_host(body: PushSubscriptionCreate) -> str:
    """The host of an endpoint the platform may send to, with keys it can encrypt for; 422 otherwise."""
    problem = endpoint_problem(body.endpoint)
    if problem is None and not valid_subscription_keys(body.keys.p256dh, body.keys.auth):
        problem = "the keys are not a P-256 point and 16 octets of secret"
    host = (urlsplit(body.endpoint).hostname or "") if problem is None else ""
    if problem is None:
        try:
            await public_addresses(host, get_resolver())
        except ValueError as error:
            problem = str(error)
    if problem is not None:
        raise unprocessable(problem)
    return host


async def register_device(
    session: AsyncSession,
    principal: Principal,
    sid: str,
    body: PushSubscriptionCreate,
    response: Response,
    *,
    installation_id: str | None,
) -> PushSubscriptionDevice:
    """The one rule of a registration, for the console and for an app (`installation_id`)."""
    if not service.enabled():
        raise _off()
    host = await _accepted_host(body)
    digest = hashlib.sha256(body.endpoint.encode()).hexdigest()
    now = utcnow()
    # `kinds` the body does not carry stay as they were: the console confirms at every load without them.
    kinds_given = "kinds" in body.model_fields_set
    kinds: list[str] = sorted(set(body.kinds))

    async def own() -> PushSubscription | None:
        return (
            await session.execute(
                select(PushSubscription).where(
                    PushSubscription.endpoint_hash == digest, PushSubscription.user_id == principal.user_id
                )
            )
        ).scalar_one_or_none()

    def confirm(existing: PushSubscription) -> PushSubscriptionDevice:
        if existing.installation_id != installation_id:
            raise _in_use()
        existing.session_id, existing.confirmed_at = sid, now
        existing.p256dh, existing.auth = body.keys.p256dh, body.keys.auth
        existing.device_name = body.device_name
        if kinds_given:
            existing.kinds = kinds
        response.status_code = status.HTTP_200_OK
        return _dto(existing, sid)

    found = await own()
    if found is not None:
        result = confirm(found)
        await session.flush()
        return result
    # The caller's row is checked before anything of another person's is touched: a refusal moves nothing.
    count = (
        await session.execute(
            select(func.count())
            .select_from(PushSubscription)
            .where(
                PushSubscription.user_id == principal.user_id,
                PushSubscription.installation_id == installation_id,
            )
        )
    ).scalar_one()
    if count >= MAX_SUBSCRIPTIONS:
        raise conflict(f"at most {MAX_SUBSCRIPTIONS} devices per person: remove one first")
    # One endpoint belongs to one person: posted by another, it moves to them. The earlier row is another
    # person's, so it is deleted in the platform scope, in THIS transaction: the move and the insert stand
    # or fall together.
    others = [PushSubscription.endpoint_hash == digest, PushSubscription.user_id != principal.user_id]
    if installation_id is not None:
        # An app's request moves an endpoint within its installation only: elsewhere it is `endpoint_in_use`.
        others.append(PushSubscription.installation_id == installation_id)
    async with in_platform_scope(session):
        moved = await session.execute(delete(PushSubscription).where(*others))
        if getattr(moved, "rowcount", 0):
            await record(
                session,
                principal,
                "push.subscription.move",
                org_id=None,
                target_type="push_subscription",
                host=host,
            )
    row = PushSubscription(
        user_id=principal.user_id,
        session_id=sid,
        installation_id=installation_id,
        endpoint=body.endpoint,
        endpoint_hash=digest,
        host=host,
        p256dh=body.keys.p256dh,
        auth=body.keys.auth,
        device_name=body.device_name,
        kinds=kinds,
        confirmed_at=now,
    )
    try:
        async with session.begin_nested():
            session.add(row)
    except IntegrityError:
        # Two first posts of one endpoint raced and the other won: this one confirms what it left.
        raced = await own()
        if raced is None:
            # The endpoint is held by a row this session does not see: another app's wall hides it.
            raise _in_use() from None
        result = confirm(raced)
        await session.flush()
        return result
    await record(
        session, principal, "push.subscription.create", org_id=None, target_type="push_subscription",
        target_id=row.id, host=host,
    )  # fmt: skip
    return _dto(row, sid)


@router.delete(
    "/me/push-subscriptions/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteMyPushSubscription",
)
async def delete_my_push_subscription(id: str, session: Db, principal: Me) -> Response:
    _person_session(principal)
    await delete_device(session, principal, id, installation_id=None)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _device(
    session: AsyncSession, principal: Principal, id: str, installation_id: str | None
) -> PushSubscription:
    row = await session.get(PushSubscription, id)
    if row is None or row.user_id != principal.user_id or row.installation_id != installation_id:
        raise not_found("Push subscription", id)
    return row


async def delete_device(
    session: AsyncSession, principal: Principal, id: str, *, installation_id: str | None
) -> None:
    row = await _device(session, principal, id, installation_id)
    await session.delete(row)
    await record(
        session,
        principal,
        "push.subscription.delete",
        org_id=None,
        target_type="push_subscription",
        target_id=id,
    )


@router.post(
    "/me/push-subscriptions/{id}/test",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="testMyPushSubscription",
)
async def test_my_push_subscription(id: str, session: Db, principal: Me) -> Response:
    """Queue a message of kind `test` for this device; once a minute at most (429 beyond)."""
    _person_session(principal)
    if not service.enabled():
        raise _off()
    row = await _device(session, principal, id, None)
    now = utcnow()
    if row.last_test_at is not None and now - service._aware(row.last_test_at) < service.TEST_EVERY:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many tests",
            "a test message is sent once a minute at most",
            retry_after=int(timedelta(minutes=1).total_seconds()),
        )
    row.last_test_at = now
    await service.queue(session, row, "test", f"{now.timestamp():.6f}", now=now)
    return Response(status_code=status.HTTP_202_ACCEPTED)
