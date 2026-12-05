# SPDX-License-Identifier: Apache-2.0
"""A personal installation's passkeys: registered, listed and deleted under My account; a sign-in or a
re-authentication on the relay door (ADR 0242 §4). The WebAuthn ceremonies are `tranibor_api.passkeys`'.

- `POST /me/passkeys/options` and `POST /me/passkeys`: the installation's one person registers a passkey from
  their own console session (a cookie, never an API token, a surface's session or anyone else's), on the relay
  door, the RP ID's origin, authenticated within `FRESHNESS_MINUTES` (at both steps: the sign-in may go stale
  during the ceremony). A passkey signs in afresh from anywhere and outlives the session that made it: a stale
  session (a phone left unlocked, a cookie taken) does not make one (ADR 0242 §3). A registration that does
  not verify still takes its challenge and is audited `passkey.registration_refused`.
- `GET /me/passkeys` and `DELETE /me/passkeys/{id}`: on either door; a deletion, authenticated within
  `FRESHNESS_MINUTES` too. Deleting a passkey ends every session it opened or last re-authenticated (whose
  freshness it vouched for), the request's own included (its cookie is cleared then).
- `POST /auth/passkey/options` and `POST /auth/passkey`: on the relay door, with no principal. Without a
  session, a verified assertion opens one (channel `passkey`, authentication time now, the relay door's
  `__Host-` cookie) that records the passkey; with the cookie of a session of the same person, it
  re-authenticates that session instead (a new cookie for the same session, its authentication time now, the
  passkey recorded as the one that re-authenticated it).
  Either is fresh for ADR 0170 and for ADR 0242 §3. A refused assertion still takes its challenge and is
  audited `passkey.refused`: the answer is one sentence that never says why.

Every route answers 404 outside the personal posture.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from tranibor_core import utcnow

from ..audit import record
from ..config import Settings
from ..db.models import Passkey, PushSubscription, User, UserSession
from ..db.session import in_platform_scope
from ..deps import Config, Db, Me, PlatformDb
from ..doors import clear_session_cookie, read_session_cookie, set_session_cookie
from ..errors import PROBLEM_JSON, conflict, not_found, unauthorized, unprocessable
from ..freshness import require_fresh_authentication
from ..logging import get_logger
from ..owner_sign_in import the_owner
from ..passkeys import (
    CHANNEL,
    REGISTRATION_REFUSED,
    SIGN_IN_REFUSED,
    PasskeyRefusedError,
    RelyingParty,
    assertion_options,
    in_the_personal_posture,
    on_the_relay_door,
    passkeys_of,
    registration_options,
    relying_party,
    verify_assertion,
    verify_registration,
)
from ..rbac import Principal
from ..schemas.passkeys import (
    PasskeyAssertionDto,
    PasskeyDto,
    PasskeyListDto,
    PasskeyOptionsDto,
    PasskeyRegistrationDto,
)
from ..security import sign_session
from .auth import open_signed_session

router = APIRouter(tags=["session"])
logger = get_logger("tranibor.passkeys")

NO_STORE = {"Cache-Control": "no-store"}
#: Why a session that is not the installation's one person's registers no passkey.
ONE_PERSON = "a passkey is registered by this installation's one person, from their own console session"
#: How recent the sign-in that registers or removes a passkey is, as recent as one that pairs a phone
#: (ADR 0242 §3-4). A stale one is told to authenticate again by its door's way (`freshness.reauth_for`): a
#: passkey on the relay door (or, holding none yet, a new pairing from the computer), a new owner ticket on
#: the loopback door.
FRESHNESS_MINUTES = 10


def _fresh(principal: Principal, gesture: str) -> None:
    require_fresh_authentication(principal, FRESHNESS_MINUTES, gesture=gesture)


def _console_session(principal: Principal) -> None:
    """The person's own console session: an API token, an embedded frame or a surface manages no passkey."""
    if principal.credential != "cookie" or principal.kind != "user":
        raise unauthorized(
            "passkeys are managed in the console, with your own session: not with an API token or a "
            "developer surface's session"
        )


async def _the_one_person(session: Any, principal: Principal) -> User:
    """The installation's one person, in their own console session: nobody else registers a passkey.

    Every sign-in of the posture opens a session of that person only (ADR 0242 §4); this holds even if a
    session of anyone else were ever presented. Read in the platform's scope, as `the_owner` reads the
    memberships."""
    _console_session(principal)
    owner = await the_owner(session)
    if owner is None or owner.id != principal.user_id:
        raise unauthorized(ONE_PERSON)
    return owner


def _party(settings: Settings) -> RelyingParty:
    party = relying_party(settings)
    if party is None:  # pragma: no cover - `on_the_relay_door` answered 404 first
        raise not_found("Relying party", "this installation's relay")
    return party


def _dto(row: Passkey) -> PasskeyDto:
    return PasskeyDto(id=row.id, name=row.name, created_at=row.created_at, last_used_at=row.last_used_at)


# ───────────────────────── My account: register, list, delete ─────────────────────────


@router.post(
    "/me/passkeys/options",
    response_model=PasskeyOptionsDto,
    operation_id="startMyPasskeyRegistration",
    dependencies=[Depends(on_the_relay_door)],
)
async def start_my_passkey_registration(
    response: Response, session: Db, principal: Me, settings: Config
) -> PasskeyOptionsDto:
    """The options of a registration: a challenge issued to this session, the relay's hostname as RP ID."""
    async with in_platform_scope(session):
        user = await _the_one_person(session, principal)
        # Who first, then how fresh: anyone but the one person is not sent to authenticate again.
        _fresh(principal, "registering a passkey")
        public_key = await registration_options(session, user, principal.session_id, _party(settings))
        await session.flush()  # while the scope still sees the row
    response.headers.update(NO_STORE)
    return PasskeyOptionsDto(public_key=public_key)


@router.post(
    "/me/passkeys",
    response_model=PasskeyDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="registerMyPasskey",
    dependencies=[Depends(on_the_relay_door)],
)
async def register_my_passkey(
    body: PasskeyRegistrationDto, request: Request, session: Db, principal: Me, settings: Config
) -> PasskeyDto | JSONResponse:
    """Verify the browser's answer to the options this session was issued, and keep the passkey.

    A registration that does not verify still spends its challenge: the refusal is answered, not raised, so
    the transaction that took the challenge commits, and the same options are not answered a second time."""
    party = _party(settings)
    async with in_platform_scope(session):
        await _the_one_person(session, principal)
        # Again at this step: the sign-in that was fresh for the options may have gone stale since. The
        # challenge is left untaken, and expires.
        _fresh(principal, "registering a passkey")
        try:
            registered = await verify_registration(
                session,
                body.credential.as_json(),
                user_id=principal.user_id,
                session_id=principal.session_id,
                party=party,
            )
        except PasskeyRefusedError as refusal:
            logger.warning("passkey.registration_refused", reason=str(refusal))
            await record(
                session,
                principal,
                "passkey.registration_refused",
                org_id=None,
                target_type="passkey",
                reason=str(refusal)[:200],
            )
            await session.flush()
            problem = unprocessable(REGISTRATION_REFUSED).to_problem(str(request.url.path))
            return JSONResponse(problem, status_code=422, media_type=PROBLEM_JSON, headers=NO_STORE)
        known = (
            await session.execute(select(Passkey.id).where(Passkey.credential_id == registered.credential_id))
        ).first()
        if known is not None:
            raise conflict("this passkey is registered already")
        row = Passkey(
            user_id=principal.user_id,
            name=body.name.strip() or body.name,
            credential_id=registered.credential_id,
            public_key=registered.public_key,
            sign_count=registered.sign_count,
            rp_id=party.id,
            transports=registered.transports,
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError as clash:  # registered by a ceremony that won a race
            raise conflict("this passkey is registered already") from clash
        await record(
            session,
            principal,
            "passkey.register",
            org_id=None,
            target_type="passkey",
            target_id=row.id,
            name=row.name,
            rp_id=row.rp_id,
        )
        await session.flush()
        return _dto(row)


@router.get(
    "/me/passkeys",
    response_model=PasskeyListDto,
    operation_id="listMyPasskeys",
    dependencies=[Depends(in_the_personal_posture)],
)
async def list_my_passkeys(session: Db, principal: Me) -> PasskeyListDto:
    """The caller's passkeys, newest first: their names and dates, never a key."""
    _console_session(principal)
    async with in_platform_scope(session):
        return PasskeyListDto(items=[_dto(row) for row in await passkeys_of(session, principal.user_id)])


@router.delete(
    "/me/passkeys/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteMyPasskey",
    dependencies=[Depends(in_the_personal_posture)],
)
async def delete_my_passkey(
    id: str, request: Request, session: Db, principal: Me, settings: Config
) -> Response:
    """Delete one of the caller's passkeys, and end every session it opened or last re-authenticated."""
    _console_session(principal)
    # A stale session does not end the sessions a passkey opened, nor take a passkey from its person.
    _fresh(principal, "removing a passkey")
    async with in_platform_scope(session):
        row = (
            await session.execute(
                select(Passkey).where(Passkey.id == id, Passkey.user_id == principal.user_id)
            )
        ).scalar_one_or_none()
        if row is None:
            raise not_found("Passkey", id)
        # The sessions it opened, and those whose last re-authentication it was: their freshness is the
        # passkey's, and a session taken, then re-authenticated with a rogue passkey, ends with it.
        opened = list(
            (
                await session.execute(
                    select(UserSession.id).where(
                        or_(UserSession.passkey_id == row.id, UserSession.reauth_passkey_id == row.id),
                        UserSession.revoked_at.is_(None),
                    )
                )
            ).scalars()
        )
        if opened:
            await session.execute(
                update(UserSession)
                .where(UserSession.id.in_(opened))
                .values(revoked_at=utcnow(), passkey_id=None, reauth_passkey_id=None)
                .execution_options(synchronize_session=False)
            )
            # ADR 0194 §6: the devices of the sessions that end are told nothing.
            await session.execute(delete(PushSubscription).where(PushSubscription.session_id.in_(opened)))
        await session.delete(row)
        await record(
            session,
            principal,
            "passkey.delete",
            org_id=None,
            target_type="passkey",
            target_id=id,
            ended=len(opened),
        )
        await session.flush()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    if principal.session_id is not None and principal.session_id in opened:
        clear_session_cookie(response, request, settings)
    return response


# ───────────────────────── the relay door: sign in, or re-authenticate ─────────────────────────


@router.post(
    "/auth/passkey/options",
    response_model=PasskeyOptionsDto,
    operation_id="startPasskeySignIn",
    dependencies=[Depends(on_the_relay_door)],
)
async def start_passkey_sign_in(
    response: Response, session: PlatformDb, settings: Config
) -> PasskeyOptionsDto:
    """The options of an assertion: a challenge, the relay's hostname, user verification; no account named."""
    public_key = await assertion_options(session, _party(settings))
    response.headers.update(NO_STORE)
    return PasskeyOptionsDto(public_key=public_key)


async def _refused(session: Any, request: Request, reason: str) -> JSONResponse:
    """One answer whatever the reason, which is logged and audited; the transaction commits, so the challenge
    stays taken and the refusal stays recorded (a regressed counter is a cloned authenticator's mark)."""
    logger.warning("passkey.refused", reason=reason)
    await record(session, None, "passkey.refused", org_id=None, target_type="passkey", reason=reason[:200])
    problem = unauthorized(SIGN_IN_REFUSED).to_problem(str(request.url.path))
    return JSONResponse(problem, status_code=401, media_type=PROBLEM_JSON, headers=NO_STORE)


async def _current_session(
    session: Any, request: Request, settings: Settings, owner: User
) -> tuple[dict[str, Any], UserSession] | None:
    """The session this request's relay cookie names, when it is the owner's and still holds; else `None`."""
    payload = read_session_cookie(request, settings)
    sid = payload.get("sid") if payload else None
    if payload is None or payload.get("sub") != owner.id or not isinstance(sid, str):
        return None
    row = await session.get(UserSession, sid)
    expires = row.expires_at if row is not None else None
    if row is None or row.user_id != owner.id or row.revoked_at is not None or expires is None:
        return None
    if (expires if expires.tzinfo else expires.replace(tzinfo=UTC)) <= utcnow():
        return None
    return payload, row


@router.post(
    "/auth/passkey",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="signInWithPasskey",
    dependencies=[Depends(on_the_relay_door)],
    responses={401: {"description": SIGN_IN_REFUSED}},
)
async def sign_in_with_passkey(
    body: PasskeyAssertionDto, request: Request, session: PlatformDb, settings: Config
) -> Response:
    """A verified assertion opens a session, or re-authenticates the current one; either is fresh now."""
    try:
        passkey = await verify_assertion(session, body.credential.as_json(), _party(settings))
    except PasskeyRefusedError as refusal:
        return await _refused(session, request, str(refusal))
    owner = await the_owner(session)
    if owner is None or owner.id != passkey.user_id:
        return await _refused(session, request, "the passkey is not the installation's one person's")
    now = int(time.time())
    moment = datetime.fromtimestamp(now, tz=UTC)
    answer = Response(status_code=status.HTTP_204_NO_CONTENT, headers=NO_STORE)
    current = await _current_session(session, request, settings, owner)
    if current is not None:
        payload, row = current
        # The same session, its authentication now: a new cookie for it, until the same expiry. The passkey
        # vouches for its freshness from now on: deleting the passkey ends it.
        row.auth_time = moment
        row.reauth_passkey_id = passkey.id
        expires = int(payload.get("exp", now))
        cookie = sign_session({**payload, "auth_time": now}, settings)
        await record(
            session,
            None,
            "auth.reauthenticate",
            org_id=None,
            target_type="session",
            target_id=row.id,
            user_id=owner.id,
            canal=CHANNEL,
            passkey=passkey.id,
        )
        set_session_cookie(answer, request, settings, cookie, max_age=max(0, expires - now))
        return answer
    opened, cookie = await open_signed_session(
        session, owner, settings, canal=CHANNEL, auth_time=now, request=request
    )
    opened.auth_time = moment
    opened.passkey_id = passkey.id
    owner.last_login_at = utcnow()
    await session.flush()
    set_session_cookie(answer, request, settings, cookie, max_age=settings.session_max_age_s)
    return answer
