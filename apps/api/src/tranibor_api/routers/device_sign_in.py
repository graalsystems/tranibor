# SPDX-License-Identifier: Apache-2.0
"""A developer surface signs in as the person: the device flow of RFC 8628, brokered by the console.

`POST /auth/device` gives the surface two codes; the person opens the console's `/device` page, signs in
through their organisation's identity provider as for any sign-in, and approves the user code; the surface,
which polls `POST /auth/device/token`, receives a session of its own. That session is the person's: it carries
the approving sign-in's authentication time, is listed and ended with the browser sessions (ADR 0130), and
ends after a period of inactivity.

What each guard is for:

- only the hashes of the codes are stored, and a device code is single-use: the exchange is one conditional
  update, so two surfaces holding the same code cannot both win;
- polling faster than `interval` answers `slow_down` and lengthens the interval (RFC 8628 §3.5);
- the page that approves needs the person's own console session: an API token, or another surface's
  session, never approves a sign-in;
- a request that names an organisation is approved only by someone that organisation's identity provider
  may have signed in: a member of it, and, when the account is bound to a tenant provider, that same tenant's.

A personal installation pairs a phone the other way round (ADR 0242 §4): the computer creates the device
authorization, already approved, and the phone exchanges it. `POST /me/device-pairings` is the owner's, on
the loopback door, with a console session whose authentication is less than 10 minutes old: a row of kind
`browser` (never `cli`, `editor` or `runner`, and never started by a surface), valid 5 minutes, whose device
code is shown once in the fragment of `https://<relay host>/pair#<code>`, as a QR code. Its guards answer in
the order a person can act on: who asks (401, 403), how fresh their sign-in is (401 `step_up_required`), then
the installation's state (409 without a relay host). A new pairing revokes the person's earlier unexpired
ones, so one QR code at most is valid at a time: a link left on a screen stops working once another is shown.
`POST /auth/device/session`, on the relay door only, exchanges it once for a browser session with the relay
door's cookie: the same conditional update as a surface's poll decides who consumes it. The device flow's own
routes never see a pairing: the poll and the approval page refuse a row of that kind, so a pairing is never
turned into a surface's bearer.

A personal runner's daemon on a hosted deployment enrols through this flow (ADR 0248 §10, ADR 0262 §2). Its
request is of kind `runner` and names its organisation and the fingerprint of the key it made; the page shows
that fingerprint for the person to compare with what their machine printed, and approving needs a sign-in less
than `RUNNER_FRESHNESS_MINUTES` old. The session the poll then opens is of kind `runner`: 10 minutes, never
renewed, carrying the fingerprint and the organisation it was granted for. The principal resolution
(`deps.refuse_outside_the_runner_routes`) lets it reach `createMyRunnerEnrolment` and
`approveMyRunnerInstance` only, and `routers/me_runners.py` spends it on one enrolment. A personal
installation serves no runner request, on either door: its runner enrols with an owner ticket on the loopback
door (ADR 0242 §4), and a code started through the relay would let a phished approval hand that client an
enrolment token.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from tranibor_core import utcnow
from tranibor_core.production import is_personal

from ..audit import record
from ..browser_sessions import RUNNER_SESSION_TTL, open_surface_session, surface_credential
from ..config import Settings, get_settings
from ..db.models import DeviceAuthorization, Membership, Organization, User
from ..db.org_aliases import current_slug
from ..db.session import in_platform_scope
from ..deps import Config, Db, Me, PlatformDb
from ..doors import RELAY, door_of, set_session_cookie
from ..errors import ApiError, conflict, forbidden, not_found, unauthorized
from ..freshness import OWNER_REAUTH, require_fresh_authentication
from ..owner_sign_in import on_the_loopback_door, the_owner
from ..schemas.identity import (
    RUNNER_CLIENT,
    DeviceAuthorizationDto,
    DeviceAuthorizationRequestDto,
    DeviceDecisionDto,
    DevicePairingDto,
    DevicePairingExchangeDto,
    DeviceRequestDto,
    DeviceTokenDto,
    DeviceTokenRequestDto,
)
from ..services import personal_runners
from ..tenant_host import org_base_url, request_base_url
from .auth import open_signed_session

router = APIRouter(tags=["session"])

#: No `0`, `O`, `1`, `I`, `L` and no vowel: a code copied by hand is not misread, and spells nothing.
ALPHABET = "BCDFGHJKMNPQRSTVWXZ23456789"
CODE_LENGTH = 8
#: RFC 8628 §3.5: each `slow_down` adds five seconds to the interval.
SLOW_DOWN_STEP_S = 5
GRANT = "urn:ietf:params:oauth:grant-type:device_code"

#: A phone's pairing (ADR 0242 §4): its own kind of device authorization, created by the computer only.
PAIRING_KIND = "browser"
#: How long a pairing link lives, and how recent the sign-in that creates one must be.
PAIRING_TTL = timedelta(minutes=5)
PAIRING_FRESHNESS_MINUTES = 10
#: The channel of the session a pairing opens, as `GET /me/sessions` lists it.
PAIRING_CHANNEL = "pairing"
#: What of the phone's `User-Agent` names it under My account (`device_authorizations.client_name`'s width).
CLIENT_NAME_CHARS = 80
#: The one answer to a pairing code that opens nothing: unknown, already exchanged, revoked or expired.
PAIRING_REFUSED = "this pairing link is not valid: show a new one on the computer"
#: The status of a pairing a newer one replaced before any phone exchanged it.
PAIRING_REVOKED = "revoked"
#: How recent the sign-in that approves a runner must be: the runner session then approves its instance under
#: that same sign-in, which `approveMyRunnerInstance` wants less than `APPROVAL_STEP_UP_MINUTES` (10) old, so
#: the daemon is left five minutes at least to enrol.
RUNNER_FRESHNESS_MINUTES = 5
#: The 404 a runner request meets on a personal installation.
RUNNER_REQUEST_ON_A_PERSONAL_INSTALLATION = (
    "a personal installation enrols its runner with an owner ticket on its loopback door, on the computer it "
    "runs on, not with the device flow"
)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def normalise(user_code: str) -> str:
    """`abcd-efgh`, ` ABCD EFGH ` and `ABCDEFGH` are one code."""
    return "".join(ch for ch in user_code.upper() if ch.isalnum())


def _display(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _error(error: str, description: str, **extra: Any) -> JSONResponse:
    """An RFC 8628 §3.5 answer: a 400 whose body is the error, not a problem document."""
    return JSONResponse(
        {"error": error, "error_description": description, **extra},
        status_code=400,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/auth/device", response_model=DeviceAuthorizationDto, operation_id="startDeviceSignIn")
async def start_device_sign_in(
    body: DeviceAuthorizationRequestDto, request: Request, session: Db, settings: Config
) -> DeviceAuthorizationDto:
    """Two codes: the surface keeps `device_code`; the person is shown `user_code` at `verification_uri`."""
    if body.client_kind == RUNNER_CLIENT:
        # A runner whose deployment serves no personal runner would be approved for nothing: 404 first.
        personal_runners.require_served()
        if is_personal(settings.env):
            # A personal installation enrols its runner with an owner ticket on the loopback door (ADR 0248
            # §10, ADR 0242 §4): a code a client started, through the relay or not, never enrols it.
            raise ApiError(404, "Not Found", RUNNER_REQUEST_ON_A_PERSONAL_INSTALLATION)
    org_slug: str | None = None
    async with in_platform_scope(session):
        if body.org:
            org_slug = await current_slug(session, body.org)
            if (
                await session.execute(select(Organization.id).where(Organization.slug == org_slug))
            ).scalar_one_or_none() is None:
                raise not_found("Organisation", body.org)
        for _ in range(5):
            device_code = secrets.token_urlsafe(32)
            user_code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
            row = DeviceAuthorization(
                device_hash=_hash(device_code),
                user_code_hash=_hash(user_code),
                client_kind=body.client_kind,
                client_name=(body.client_name or "").strip()[:80] or None,
                org_slug=org_slug,
                fingerprint=body.fingerprint,
                status="pending",
                expires_at=utcnow() + timedelta(seconds=settings.device_code_ttl_s),
                interval_s=settings.device_poll_interval_s,
            )
            try:
                async with session.begin_nested():
                    session.add(row)
                    await session.flush()
            except IntegrityError:  # a user code already taken: draw another
                continue
            break
        else:  # pragma: no cover - 27^8 codes, five draws
            raise ApiError(503, "Try again", "no free sign-in code")
    # The page where the person signs in: the organisation's verified host when it has one, else the door
    # the request came in on (a verified host or the instance's), ADR 0175 S74-03.
    door = (
        await org_base_url(org_slug, settings)
        if org_slug
        else await request_base_url(request.headers, settings)
    )
    base = door + "/device"
    return DeviceAuthorizationDto(
        device_code=device_code,
        user_code=_display(user_code),
        verification_uri=base,
        verification_uri_complete=f"{base}?user_code={_display(user_code)}",
        expires_in=settings.device_code_ttl_s,
        interval=settings.device_poll_interval_s,
    )


@router.post(
    "/auth/device/token",
    response_model=DeviceTokenDto,
    operation_id="pollDeviceToken",
    responses={400: {"description": "An RFC 8628 error"}},
)
async def poll_device_token(
    body: DeviceTokenRequestDto, request: Request, session: Db, settings: Config
) -> Response | DeviceTokenDto:
    async with in_platform_scope(session):
        answer = await _poll(body, request, session, settings)
        # Written while the scope still sees the row: flushed at commit, under the caller's scope, the
        # row's RLS would hide it and the UPDATE would match nothing.
        await session.flush()
    return answer


async def _poll(
    body: DeviceTokenRequestDto, request: Request, session: Db, settings: Config
) -> Response | DeviceTokenDto:
    row = (
        await session.execute(
            select(DeviceAuthorization).where(
                DeviceAuthorization.device_hash == _hash(body.device_code),
                DeviceAuthorization.client_kind != PAIRING_KIND,
            )
        )
    ).scalar_one_or_none()
    if (
        row is None
    ):  # a pairing's code included: it is exchanged on the relay door only, for a browser session
        return _error("invalid_grant", "unknown device code")
    now = utcnow()
    if row.status == "consumed" or _aware(row.expires_at) <= now:
        return _error("expired_token", "the device code expired or was already used")
    if row.last_polled_at is not None and (now - _aware(row.last_polled_at)).total_seconds() < row.interval_s:
        row.interval_s += SLOW_DOWN_STEP_S
        row.last_polled_at = now
        return _error("slow_down", "poll no faster than `interval`", interval=row.interval_s)
    row.last_polled_at = now
    if row.status == "pending":
        return _error("authorization_pending", "the person has not decided yet")
    if row.status == "denied":
        return _error("access_denied", "the person refused this sign-in")
    # approved: one conditional update decides who consumes the code
    won = await session.execute(
        update(DeviceAuthorization)
        .where(DeviceAuthorization.id == row.id, DeviceAuthorization.status == "approved")
        .values(status="consumed")
    )
    if not getattr(won, "rowcount", 0):
        return _error("expired_token", "the device code expired or was already used")
    user = await session.get(User, row.user_id) if row.user_id else None
    if user is None:
        return _error("access_denied", "the account no longer exists")
    granted: Organization | None = None
    if row.client_kind == RUNNER_CLIENT:
        # The organisation whose runner the person approved this machine for, as the session will carry it.
        granted = (
            await session.execute(select(Organization).where(Organization.slug == row.org_slug))
        ).scalar_one_or_none()
        if granted is None or row.fingerprint is None:
            return _error("access_denied", "the organisation this runner was approved for no longer exists")
    opened = await open_surface_session(
        session,
        user,
        kind=row.client_kind,
        client_name=row.client_name,
        auth_time=row.auth_time,
        request=request,
        settings=settings,
    )
    if granted is not None:
        # The grant the person approved, carried by the session: this fingerprint, in this organisation.
        opened.runner_fingerprint = row.fingerprint
        opened.runner_org_id = granted.id
        await session.flush()
    await record(
        session,
        None,
        "session.surface.open",
        org_id=None,
        target_type="session",
        target_id=opened.id,
        kind=row.client_kind,
        user_id=user.id,
    )
    lifetime = (
        int(RUNNER_SESSION_TTL.total_seconds())
        if row.client_kind == RUNNER_CLIENT
        else settings.surface_session_idle_s
    )
    return DeviceTokenDto(
        access_token=surface_credential(opened, settings),
        session_id=opened.id,
        kind=row.client_kind,
        expires_in=lifetime,
        auth_time=row.auth_time,
    )


def _console_only(principal: Any) -> None:
    """The person's own console session decides: nothing that holds a token can approve a sign-in."""
    if principal.credential != "cookie" or principal.kind != "user":
        raise forbidden(
            "a sign-in is approved in the console, with your own session: not with an API token, "
            "an embed token or another developer surface's session"
        )


async def _pending(session: Db, user_code: str) -> DeviceAuthorization:
    row = (
        await session.execute(
            select(DeviceAuthorization).where(
                DeviceAuthorization.user_code_hash == _hash(normalise(user_code)),
                # A pairing has no code to approve: the computer created it approved.
                DeviceAuthorization.client_kind != PAIRING_KIND,
            )
        )
    ).scalar_one_or_none()
    if row is None or _aware(row.expires_at) <= utcnow() or row.status == "consumed":
        raise not_found("Sign-in code", "this code")
    return row


@router.get(
    "/auth/device/requests/{user_code}", response_model=DeviceRequestDto, operation_id="getDeviceRequest"
)
async def get_device_request(user_code: str, session: Db, principal: Me) -> DeviceRequestDto:
    _console_only(principal)
    async with in_platform_scope(session):
        row = await _pending(session, user_code)
        return DeviceRequestDto(
            user_code=_display(normalise(user_code)),
            client_kind=row.client_kind,
            client_name=row.client_name,
            org=row.org_slug,
            fingerprint=row.fingerprint,
            expires_at=row.expires_at,
        )


async def _may_approve(session: Db, user: User, org_slug: str) -> bool:
    """A member of the organisation the request names; and, when the account is bound to a tenant's own
    identity provider (`tenant:<org id>:<sub>`, ADR 0108), the provider of THAT organisation."""
    org = (
        await session.execute(select(Organization).where(Organization.slug == org_slug))
    ).scalar_one_or_none()
    if org is None:
        return False
    member = (
        await session.execute(
            select(Membership.id).where(Membership.user_id == user.id, Membership.org_id == org.id).limit(1)
        )
    ).first()
    if member is None:
        return False
    subject = user.oidc_sub or ""
    return not subject.startswith("tenant:") or subject.split(":", 2)[1] == org.id


@router.post(
    "/auth/device/requests/{user_code}/decision",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="decideDeviceRequest",
)
async def decide_device_request(
    user_code: str, body: DeviceDecisionDto, session: Db, principal: Me
) -> Response:
    _console_only(principal)
    async with in_platform_scope(session):
        row = await _pending(session, user_code)
        if row.status != "pending":
            raise conflict("this sign-in was already decided")
        user = await session.get(User, principal.user_id)
        if user is None:
            raise unauthorized()
        if body.decision == "approve":
            if row.org_slug and not await _may_approve(session, user, row.org_slug):
                raise forbidden(
                    f"this sign-in asks for the identity provider of {row.org_slug}: "
                    "yours is not that organisation's"
                )
            if row.client_kind == RUNNER_CLIENT:
                # Who first, then how fresh: a person who may not approve it is not sent to sign in again.
                require_fresh_authentication(
                    principal, RUNNER_FRESHNESS_MINUTES, gesture="approving a machine as your personal runner"
                )
            row.status = "approved"
            row.user_id = user.id
            moment = principal.authenticated_at
            row.auth_time = datetime.fromtimestamp(moment, tz=UTC) if moment is not None else None
        else:
            row.status = "denied"
        await record(
            session,
            principal,
            "session.surface.approve" if body.decision == "approve" else "session.surface.deny",
            org_id=None,
            target_type="device_authorization",
            target_id=row.id,
            kind=row.client_kind,
            # A runner's: which machine the person approved or refused, as the page showed it to them.
            **({"fingerprint": row.fingerprint} if row.fingerprint else {}),
        )
        await session.flush()  # while the scope still sees the row (see `poll_device_token`)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ───────────────────────── a phone paired from the computer (ADR 0242 §4) ─────────────────────────


def relay_base(settings: Settings) -> str | None:
    """`https://<relay host>`: the installation's public URL when it is https with a host, else `None`.

    A personal installation's public URL is the relay's hostname once `tranibor local relay enable` has given
    it one (ADR 0244 §6); before that it is the loopback console's, which a phone cannot open.
    """
    parts = urlsplit(settings.public_url.strip())
    if parts.scheme.lower() != "https" or not parts.hostname:
        return None
    return f"https://{parts.netloc}"


def on_the_relay_door(request: Request) -> None:
    """The exchange exists on the relay door of a personal installation only: elsewhere, 404 as for an unknown
    route, before the body is read."""
    if door_of(request, get_settings()) != RELAY:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


@router.post(
    "/me/device-pairings",
    response_model=DevicePairingDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createMyDevicePairing",
    dependencies=[Depends(on_the_loopback_door)],
)
async def create_my_device_pairing(
    response: Response, session: Db, principal: Me, settings: Config
) -> DevicePairingDto:
    """A one-time link that pairs a phone, made on the computer: a device authorization already approved."""
    if principal.credential != "cookie" or principal.kind != "user":
        raise unauthorized(
            "a phone is paired from the console on this computer, with your own session: not with an API "
            "token or a developer surface's session"
        )
    async with in_platform_scope(session):
        owner = await the_owner(session)
        if owner is None or owner.id != principal.user_id:
            raise forbidden("only the installation's person pairs a phone with it")
        # Freshness before the installation's state: a stale sign-in is asked to sign in again whatever the
        # relay, and a person told to enable one is never then told their sign-in is too old.
        require_fresh_authentication(
            principal, PAIRING_FRESHNESS_MINUTES, gesture="creating a pairing", reauth=OWNER_REAUTH
        )
        authenticated_at = principal.authenticated_at
        if authenticated_at is None:  # pragma: no cover - the freshness check refuses a session without one
            raise unauthorized()
        base = relay_base(settings)
        if base is None:
            raise conflict(
                "this installation is reachable through no relay yet, so a phone could not open the link: "
                "run `tranibor local relay enable` on this computer, then create the pairing again"
            )
        now = utcnow()
        # One valid link at a time: the person's earlier pairings no phone has exchanged yet are revoked, in
        # the transaction that writes the new one. An exchange racing this update loses it or wins it whole:
        # the exchange's own conditional update asks for `approved`.
        revoked = await session.execute(
            update(DeviceAuthorization)
            .where(
                DeviceAuthorization.user_id == owner.id,
                DeviceAuthorization.client_kind == PAIRING_KIND,
                DeviceAuthorization.status == "approved",
                DeviceAuthorization.expires_at > now,
            )
            .values(status=PAIRING_REVOKED)
            .execution_options(synchronize_session=False)
        )
        device_code = secrets.token_urlsafe(32)
        row = DeviceAuthorization(
            device_hash=_hash(device_code),
            # No code to type: the column is unique and required, so it holds the digest of a value nobody
            # keeps, which no approval page can name.
            user_code_hash=_hash(f"pairing:{secrets.token_urlsafe(32)}"),
            client_kind=PAIRING_KIND,
            status="approved",
            user_id=owner.id,
            auth_time=datetime.fromtimestamp(authenticated_at, tz=UTC),
            expires_at=now + PAIRING_TTL,
            interval_s=settings.device_poll_interval_s,
        )
        session.add(row)
        await session.flush()
        await record(
            session,
            principal,
            "device.pairing.create",
            org_id=None,
            target_type="device_authorization",
            target_id=row.id,
            kind=PAIRING_KIND,
            revoked=int(getattr(revoked, "rowcount", 0) or 0),
        )
        await session.flush()  # while the scope still sees the row (see `poll_device_token`)
    response.headers["Cache-Control"] = "no-store"
    return DevicePairingDto(url=f"{base}/pair#{device_code}", expires_at=row.expires_at)


@router.post(
    "/auth/device/session",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="exchangeDevicePairing",
    dependencies=[Depends(on_the_relay_door)],
)
async def exchange_device_pairing(
    body: DevicePairingExchangeDto, request: Request, session: PlatformDb, settings: Config
) -> Response:
    """The phone's half: the code its link carried, exchanged once for a browser session on the relay door."""
    now = utcnow()
    row = (
        await session.execute(
            select(DeviceAuthorization).where(
                DeviceAuthorization.device_hash == _hash(body.code),
                DeviceAuthorization.client_kind == PAIRING_KIND,
            )
        )
    ).scalar_one_or_none()
    if row is None or row.user_id is None:
        raise unauthorized(PAIRING_REFUSED)
    client_name = request.headers.get("user-agent", "").strip()[:CLIENT_NAME_CHARS] or None
    # One conditional update decides who consumes the code: of two phones holding it, one wins.
    won = await session.execute(
        update(DeviceAuthorization)
        .where(
            DeviceAuthorization.id == row.id,
            DeviceAuthorization.status == "approved",
            DeviceAuthorization.expires_at > now,
        )
        .values(status="consumed", client_name=client_name, last_polled_at=now)
        # Decided by the database alone: the loaded row is not re-evaluated in Python.
        .execution_options(synchronize_session=False)
    )
    if not getattr(won, "rowcount", 0):
        raise unauthorized(PAIRING_REFUSED)
    owner = await the_owner(session)
    if owner is None or owner.id != row.user_id:
        raise unauthorized(PAIRING_REFUSED)
    # Never fresher than the sign-in that created the pairing, as a surface session is bound to its approval.
    auth_time = _aware(row.auth_time) if row.auth_time is not None else None
    opened, cookie = await open_signed_session(
        session,
        owner,
        settings,
        canal=PAIRING_CHANNEL,
        auth_time=int(auth_time.timestamp()) if auth_time is not None else None,
        request=request,
    )
    opened.kind = PAIRING_KIND
    opened.client_name = client_name
    opened.auth_time = auth_time
    await record(
        session,
        None,
        "device.paired",
        org_id=None,
        target_type="session",
        target_id=opened.id,
        user_id=owner.id,
        client_name=client_name,
        ip=opened.ip,
        pairing=row.id,
    )
    await session.flush()
    answer = Response(status_code=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"})
    set_session_cookie(answer, request, settings, cookie, max_age=settings.session_max_age_s)
    return answer
