# SPDX-License-Identifier: Apache-2.0
"""A software WebAuthn authenticator for tests, on `cryptography` alone (ADR 0242 §4, S89-14).

It answers `navigator.credentials.create` and `navigator.credentials.get` as a browser would hand the result
to the console: `PublicKeyCredential.toJSON()`, base64url everywhere. It holds one P-256 key (ES256) per
credential and a signature counter it raises at each assertion, and writes its CBOR by hand, so that nothing
it sends is encoded by the library the API verifies with. What a test needs to forge is a parameter: the
origin the browser would have written, the counter, the user-verification flag.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import struct
from dataclasses import dataclass, field
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

#: Authenticator data flags (WebAuthn §6.1).
USER_PRESENT = 0x01
USER_VERIFIED = 0x04
ATTESTED_DATA = 0x40
#: COSE: an EC2 key on P-256, for ES256.
COSE_KTY, COSE_ALG, COSE_CRV, COSE_X, COSE_Y = 1, 3, -1, -2, -3
EC2, ES256, P256 = 2, -7, 1
#: A software authenticator's AAGUID: all zeros, as `none` attestation allows.
AAGUID = bytes(16)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64url(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _head(major: int, value: int) -> bytes:
    if value < 24:
        return bytes([major << 5 | value])
    if value < 0x100:
        return bytes([major << 5 | 24, value])
    if value < 0x10000:
        return bytes([major << 5 | 25]) + struct.pack(">H", value)
    return bytes([major << 5 | 26]) + struct.pack(">I", value)


def cbor(value: Any) -> bytes:
    """The CBOR of an int, bytes, a text string or a map of them (RFC 8949 §3.1), nothing more."""
    if isinstance(value, bool):  # pragma: no cover - not used by WebAuthn's structures here
        raise TypeError("no booleans")
    if isinstance(value, int):
        return _head(0, value) if value >= 0 else _head(1, -1 - value)
    if isinstance(value, bytes):
        return _head(2, len(value)) + value
    if isinstance(value, str):
        encoded = value.encode()
        return _head(3, len(encoded)) + encoded
    if isinstance(value, dict):
        return _head(5, len(value)) + b"".join(cbor(key) + cbor(item) for key, item in value.items())
    raise TypeError(f"no CBOR for {type(value).__name__}")


@dataclass
class Credential:
    """One passkey the authenticator holds: its id, its key, the person it was created for, its counter."""

    rp_id: str
    user_handle: bytes
    id: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    key: ec.EllipticCurvePrivateKey = field(default_factory=lambda: ec.generate_private_key(ec.SECP256R1()))
    sign_count: int = 0

    def cose_public_key(self) -> bytes:
        numbers = self.key.public_key().public_numbers()
        return cbor(
            {
                COSE_KTY: EC2,
                COSE_ALG: ES256,
                COSE_CRV: P256,
                COSE_X: numbers.x.to_bytes(32, "big"),
                COSE_Y: numbers.y.to_bytes(32, "big"),
            }
        )

    def clone(self) -> Credential:
        """The same key and id, with the counter where it is now: what a copied authenticator would hold."""
        return Credential(
            rp_id=self.rp_id,
            user_handle=self.user_handle,
            id=self.id,
            key=self.key,
            sign_count=self.sign_count,
        )


def _client_data(kind: str, challenge: str, origin: str, cross_origin: bool = False) -> bytes:
    return json.dumps(
        {"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": cross_origin},
        separators=(",", ":"),
    ).encode()


def _flags(user_verified: bool, extra: int = 0) -> int:
    return USER_PRESENT | (USER_VERIFIED if user_verified else 0) | extra


def create(
    options: dict[str, Any],
    *,
    origin: str,
    user_verified: bool = True,
    rp_id: str | None = None,
    credential: Credential | None = None,
) -> tuple[Credential, dict[str, Any]]:
    """`navigator.credentials.create(options)`: a new credential and its `RegistrationResponseJSON`.

    `rp_id` overrides the options' own, as a browser on another site would write it; `credential` is one the
    authenticator already holds, answered again (an `excludeCredentials` it ignored).
    """
    relying_party = rp_id or str(options["rp"]["id"])
    if credential is None:
        credential = Credential(rp_id=relying_party, user_handle=unb64url(str(options["user"]["id"])))
    attested = AAGUID + struct.pack(">H", len(credential.id)) + credential.id + credential.cose_public_key()
    authenticator_data = (
        hashlib.sha256(relying_party.encode()).digest()
        + bytes([_flags(user_verified, ATTESTED_DATA)])
        + struct.pack(">I", credential.sign_count)
        + attested
    )
    client_data = _client_data("webauthn.create", str(options["challenge"]), origin)
    attestation = cbor({"fmt": "none", "attStmt": {}, "authData": authenticator_data})
    return credential, {
        "id": b64url(credential.id),
        "rawId": b64url(credential.id),
        "type": "public-key",
        "authenticatorAttachment": "platform",
        "clientExtensionResults": {},
        "response": {
            "clientDataJSON": b64url(client_data),
            "attestationObject": b64url(attestation),
            "transports": ["internal"],
        },
    }


def get(
    credential: Credential,
    options: dict[str, Any],
    *,
    origin: str,
    user_verified: bool = True,
    sign_count: int | None = None,
    cross_origin: bool = False,
    user_handle: bytes | None = None,
    without_user_handle: bool = False,
) -> dict[str, Any]:
    """`navigator.credentials.get(options)` answered by `credential`: its `AuthenticationResponseJSON`.

    The counter goes up by one unless `sign_count` names the value to send (a cloned or replayed
    authenticator); `cross_origin` is a ceremony run in a frame of another origin; `user_handle` replaces the
    credential's own, and `without_user_handle` sends none (`null`, as the console writes an absent one).
    """
    credential.sign_count = credential.sign_count + 1 if sign_count is None else sign_count
    rp_id = str(options.get("rpId") or credential.rp_id)
    authenticator_data = (
        hashlib.sha256(rp_id.encode()).digest()
        + bytes([_flags(user_verified)])
        + struct.pack(">I", credential.sign_count)
    )
    client_data = _client_data("webauthn.get", str(options["challenge"]), origin, cross_origin)
    signature = credential.key.sign(
        authenticator_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256())
    )
    return {
        "id": b64url(credential.id),
        "rawId": b64url(credential.id),
        "type": "public-key",
        "authenticatorAttachment": "platform",
        "clientExtensionResults": {},
        "response": {
            "clientDataJSON": b64url(client_data),
            "authenticatorData": b64url(authenticator_data),
            "signature": b64url(signature),
            "userHandle": None
            if without_user_handle
            else b64url(credential.user_handle if user_handle is None else user_handle),
        },
    }
