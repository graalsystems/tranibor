# SPDX-License-Identifier: Apache-2.0
"""Passkeys sign the owner in, and re-authenticate them, on a personal installation's relay door (ADR 0242).

A personal installation reached through its relay (ADR 0244) has no identity provider and no password. Its one
person registers passkeys from a session they already hold on the relay door (a phone paired from the
computer, S89-13, or a passkey's own), and a passkey then opens a session there, or re-authenticates the
current one.

What holds, and why:

- **The relying party is the relay's hostname.** The RP ID is the host of `TRANIBOR_PUBLIC_URL` when it is
  https with a hostname (`tranibor local relay enable` writes it, ADR 0244 §6), the expected origin that URL's
  `https://host[:port]`. Without one there is no relying party: nothing is offered and every route answers
  404. The loopback door's origin (`http://127.0.0.1`) is not the RP ID's: a browser there could not use a
  passkey for the relay's host, so registration and sign-in answer 404 on that door. A passkey keeps the RP ID
  it was registered for; one registered for another relay never signs in.
- **User verification is required**, at registration and at each assertion, and a passkey is discoverable
  (`residentKey: required`): a sign-in names no account, and no credential id goes to a caller not signed in.
- **A challenge is single use, lives 5 minutes, and is kept as its digest** (`passkey_challenges`): the
  ceremony's client data names the challenge, which finds its row; one conditional DELETE takes it, so two
  ceremonies on one challenge cannot both win. A registration challenge is issued to one person's one session
  and taken by that session only.
- **The verification is py_webauthn's** (`webauthn`): the client data's type, challenge and origin, the RP
  ID's hash, user presence and verification, the attestation statement, the signature, and a signature counter
  that goes up (an authenticator without one sends 0 every time, which WebAuthn allows). This module adds what
  the library leaves to the relying party: a `crossOrigin` ceremony is refused, the credential id the browser
  names must be the one the authenticator attested, the user handle must be there and be the person's (a
  discoverable sign-in names no account otherwise), and the new counter is written by a conditional UPDATE, so
  that two assertions racing on one counter value cannot both pass (`test_passkeys.py` stages that race).
- **A refusal never says why**: the reason is logged and audited (`passkey.refused`,
  `passkey.registration_refused`), the caller reads one sentence. A regressed counter is how a cloned
  authenticator shows itself.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import ipaddress
import json
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, status
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.production import is_personal
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import options_to_json_dict
from webauthn.helpers.cose import COSEAlgorithmIdentifier
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AttestationConveyancePreference,
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .config import Settings, get_settings
from .db.models import Passkey, PasskeyChallenge, User
from .doors import RELAY, door_of
from .logging import get_logger

logger = get_logger("tranibor.passkeys")

#: The relying party's name, as the browser shows it beside the passkey.
RP_NAME = "Tranibor"
#: How long a challenge lives, and how long the browser is told to wait for the person (WebAuthn's `timeout`).
CHALLENGE_TTL = timedelta(minutes=5)
CHALLENGE_BYTES = 32
REGISTER = "register"
ASSERT = "assert"
#: The channel of a session a passkey opened, as `GET /me/sessions` lists it.
CHANNEL = "passkey"
#: The algorithms a passkey may use: Ed25519, ES256 (every platform authenticator), RS256 (Windows Hello).
ALGORITHMS = [
    COSEAlgorithmIdentifier.EDDSA,
    COSEAlgorithmIdentifier.ECDSA_SHA_256,
    COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256,
]
#: The one answer to an assertion that opens nothing, whatever the reason.
SIGN_IN_REFUSED = "this passkey did not sign you in: try again, or pair this phone from the computer"
#: The one answer to a registration that does not verify, whatever the reason.
REGISTRATION_REFUSED = (
    "this passkey could not be registered: the browser's answer did not verify for this installation's relay "
    "address, with your screen lock, within five minutes of asking: try again"
)


class PasskeyRefusedError(Exception):
    """A ceremony that does not verify; its message is the reason, logged and audited, never answered."""


@dataclass(frozen=True)
class RelyingParty:
    """The relay's hostname (the RP ID) and the origin a browser writes in its client data."""

    id: str
    origin: str


def relying_party(settings: Settings) -> RelyingParty | None:
    """The relying party of this installation: the personal posture, with an https public URL naming a host.

    An IP address is no RP ID (WebAuthn §5.1.3): there is no relying party then, as without a relay at all.
    """
    if not is_personal(settings.env):
        return None
    parts = urlsplit(settings.public_url.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() != "https" or not host:
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    origin = f"https://{host}" if port in {None, 443} else f"https://{host}:{port}"
    return RelyingParty(id=host, origin=origin)


def in_the_personal_posture(request: Request) -> None:
    """A passkey route exists in the personal posture only: elsewhere, 404 as for an unknown route."""
    if not is_personal(get_settings().env):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


def on_the_relay_door(request: Request) -> None:
    """Registration and sign-in exist on the relay door of an installation with a relying party only:
    elsewhere, 404 as for an unknown route, before the body is read."""
    settings = get_settings()
    if door_of(request, settings) != RELAY or relying_party(settings) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64url(value: str) -> bytes:
    """Strict base64url, padded or not; `ValueError` for anything else."""
    if not value or any(char not in _B64URL for char in value.rstrip("=")):
        raise ValueError("not base64url")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


_B64URL = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def _digest(challenge: bytes) -> str:
    return hashlib.sha256(challenge).hexdigest()


def _user_handle(user: User) -> bytes:
    """The WebAuthn user handle: the account's id, never its address (WebAuthn §14.6.1)."""
    return user.id.encode()


def _transports(values: list[str]) -> list[AuthenticatorTransport]:
    known = {transport.value: transport for transport in AuthenticatorTransport}
    return [known[value] for value in values if value in known]


# ───────────────────────── challenges: digests, single use, five minutes ─────────────────────────


async def issue_challenge(
    session: AsyncSession, purpose: str, *, user_id: str | None = None, session_id: str | None = None
) -> bytes:
    """A new challenge for `purpose`, recorded as its digest; the expired ones are dropped on the way."""
    now = utcnow()
    await session.execute(
        delete(PasskeyChallenge)
        .where(PasskeyChallenge.expires_at <= now)
        .execution_options(synchronize_session=False)
    )
    challenge = secrets.token_bytes(CHALLENGE_BYTES)
    session.add(
        PasskeyChallenge(
            challenge_hash=_digest(challenge),
            purpose=purpose,
            user_id=user_id,
            session_id=session_id,
            expires_at=now + CHALLENGE_TTL,
        )
    )
    await session.flush()
    return challenge


def client_data(credential: Mapping[str, Any]) -> dict[str, Any]:
    """The ceremony's client data, as the browser wrote it; `PasskeyRefusedError` when it cannot be read."""
    response = credential.get("response")
    encoded = response.get("clientDataJSON") if isinstance(response, Mapping) else None
    if not isinstance(encoded, str):
        raise PasskeyRefusedError("no clientDataJSON")
    try:
        data = json.loads(unb64url(encoded))
    except (ValueError, binascii.Error) as error:
        raise PasskeyRefusedError("clientDataJSON is not base64url JSON") from error
    if not isinstance(data, dict):
        raise PasskeyRefusedError("clientDataJSON is not an object")
    if data.get("crossOrigin") is True:
        raise PasskeyRefusedError("a cross-origin ceremony")
    return data


def challenge_of(data: Mapping[str, Any]) -> bytes:
    challenge = data.get("challenge")
    if not isinstance(challenge, str):
        raise PasskeyRefusedError("no challenge in the client data")
    try:
        return unb64url(challenge)
    except (ValueError, binascii.Error) as error:
        raise PasskeyRefusedError("the client data's challenge is not base64url") from error


async def take_challenge(
    session: AsyncSession,
    challenge: bytes,
    purpose: str,
    *,
    user_id: str | None = None,
    session_id: str | None = None,
) -> None:
    """Take `challenge` once, for `purpose` (for a registration, its person and session too), unexpired.

    One conditional DELETE decides: of two ceremonies on one challenge, one takes it."""
    query = delete(PasskeyChallenge).where(
        PasskeyChallenge.challenge_hash == _digest(challenge),
        PasskeyChallenge.purpose == purpose,
        PasskeyChallenge.expires_at > utcnow(),
    )
    if purpose == REGISTER:
        query = query.where(
            PasskeyChallenge.user_id == user_id,
            PasskeyChallenge.session_id == session_id
            if session_id is not None
            else PasskeyChallenge.session_id.is_(None),
        )
    taken = await session.execute(query.execution_options(synchronize_session=False))
    if getattr(taken, "rowcount", 0) != 1:
        raise PasskeyRefusedError("the challenge was not issued for this, was taken already, or expired")


# ───────────────────────── registration ─────────────────────────


async def passkeys_of(session: AsyncSession, user_id: str) -> list[Passkey]:
    """The person's passkeys, newest first."""
    query = select(Passkey).where(Passkey.user_id == user_id).order_by(Passkey.created_at.desc(), Passkey.id)
    return list((await session.execute(query)).scalars().all())


async def registration_options(
    session: AsyncSession, user: User, session_id: str | None, party: RelyingParty
) -> dict[str, Any]:
    """`PublicKeyCredentialCreationOptionsJSON` for `user`, with a challenge issued to this session."""
    held = await passkeys_of(session, user.id)
    challenge = await issue_challenge(session, REGISTER, user_id=user.id, session_id=session_id)
    options = generate_registration_options(
        rp_id=party.id,
        rp_name=RP_NAME,
        user_name=user.email,
        user_id=_user_handle(user),
        user_display_name=user.display_name or user.email,
        challenge=challenge,
        timeout=int(CHALLENGE_TTL.total_seconds() * 1000),
        attestation=AttestationConveyancePreference.NONE,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(
                id=unb64url(row.credential_id), transports=_transports(row.transports)
            )
            for row in held
        ],
        supported_pub_key_algs=ALGORITHMS,
    )
    return options_to_json_dict(options)


@dataclass(frozen=True)
class Registered:
    credential_id: str
    public_key: bytes
    sign_count: int
    transports: list[str]


async def verify_registration(
    session: AsyncSession,
    credential: Mapping[str, Any],
    *,
    user_id: str,
    session_id: str | None,
    party: RelyingParty,
) -> Registered:
    """Take the registration's challenge and verify the browser's answer; `PasskeyRefusedError` otherwise."""
    challenge = challenge_of(client_data(credential))
    await take_challenge(session, challenge, REGISTER, user_id=user_id, session_id=session_id)
    try:
        verified = verify_registration_response(
            credential=dict(credential),
            expected_challenge=challenge,
            expected_rp_id=party.id,
            expected_origin=party.origin,
            require_user_presence=True,
            require_user_verification=True,
            supported_pub_key_algs=ALGORITHMS,
        )
        named = unb64url(str(credential.get("rawId", "")))
    except (WebAuthnException, ValueError, TypeError, KeyError, binascii.Error) as error:
        raise PasskeyRefusedError(f"{type(error).__name__}: {error}") from error
    if named != verified.credential_id:
        raise PasskeyRefusedError("the credential id named is not the one the authenticator attested")
    response = credential.get("response")
    reported = response.get("transports") if isinstance(response, Mapping) else None
    transports = (
        [str(value) for value in reported if isinstance(value, str)] if isinstance(reported, list) else []
    )
    return Registered(
        credential_id=b64url(verified.credential_id),
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        transports=transports[:8],
    )


# ───────────────────────── assertion ─────────────────────────


async def assertion_options(session: AsyncSession, party: RelyingParty) -> dict[str, Any]:
    """`PublicKeyCredentialRequestOptionsJSON`: a challenge, the RP ID, user verification; no credential."""
    challenge = await issue_challenge(session, ASSERT)
    options = generate_authentication_options(
        rp_id=party.id,
        challenge=challenge,
        timeout=int(CHALLENGE_TTL.total_seconds() * 1000),
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return options_to_json_dict(options)


async def verify_assertion(
    session: AsyncSession, credential: Mapping[str, Any], party: RelyingParty
) -> Passkey:
    """Take the assertion's challenge, find its passkey and verify it, then record its counter.

    Returns the passkey; `PasskeyRefusedError` for anything that does not hold."""
    challenge = challenge_of(client_data(credential))
    await take_challenge(session, challenge, ASSERT)
    try:
        named = b64url(unb64url(str(credential.get("rawId", ""))))
    except (ValueError, binascii.Error) as error:
        raise PasskeyRefusedError("the credential id is not base64url") from error
    passkey = (
        await session.execute(select(Passkey).where(Passkey.credential_id == named))
    ).scalar_one_or_none()
    if passkey is None:
        raise PasskeyRefusedError("no such passkey")
    if passkey.rp_id != party.id:
        raise PasskeyRefusedError(f"a passkey of another relying party ({passkey.rp_id})")
    try:
        verified = verify_authentication_response(
            credential=dict(credential),
            expected_challenge=challenge,
            expected_rp_id=party.id,
            expected_origin=party.origin,
            credential_public_key=passkey.public_key,
            credential_current_sign_count=passkey.sign_count,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, TypeError, KeyError, binascii.Error) as error:
        raise PasskeyRefusedError(f"{type(error).__name__}: {error}") from error
    response = credential.get("response")
    handle = response.get("userHandle") if isinstance(response, Mapping) else None
    # A discoverable sign-in names no account, so the authenticator's user handle is what names the person,
    # and it must be there (WebAuthn §7.2 step 6): an assertion without one, or with an empty one, is refused.
    if not isinstance(handle, str) or not handle:
        raise PasskeyRefusedError("no user handle in a discoverable sign-in")
    try:
        named_person = unb64url(handle)
    except (ValueError, binascii.Error) as error:
        raise PasskeyRefusedError("the user handle is not base64url") from error
    if named_person != passkey.user_id.encode():
        raise PasskeyRefusedError("the user handle is not the passkey's person")
    counter = verified.new_sign_count
    # The counter the verification read may have moved since: written only if it still goes up (an
    # authenticator without a counter sends 0, and its passkey's stays 0).
    goes_up = Passkey.sign_count < counter if counter > 0 else Passkey.sign_count == 0
    moved = await session.execute(
        update(Passkey)
        .where(Passkey.id == passkey.id, goes_up)
        .values(sign_count=counter, last_used_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    if getattr(moved, "rowcount", 0) != 1:
        raise PasskeyRefusedError("the signature counter did not go up (raced)")
    await session.refresh(passkey)
    return passkey
