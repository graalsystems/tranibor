# SPDX-License-Identifier: Apache-2.0
"""Web Push, sent from the installation to a push service (ADR 0194 §4, §5).

RFC 8291 (message encryption, content coding `aes128gcm` of RFC 8188) and RFC 8292 (VAPID) on `cryptography`
and PyJWT: no push library and no vendor's SDK. `HttpWebPushSender` posts to the subscription's endpoint
(RFC 8030) from the installation itself, to the address it checked and to nothing else, with no redirect;
`FakeWebPushSender` records what it would send (ADR 0005).

The functions here are pure: `encrypt` takes the salt and the sender's key as arguments so that RFC 8291's
Appendix A is a known answer (`tests/test_web_push.py`).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import os
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ..documents.web import is_private_address

#: Every plaintext record is padded to this many octets (ADR 0194 §4): its size tells a push
#: service nothing of
#: a message's kind or line.
PADDED_TO = 1024
#: RFC 8188's record size, in the header; RFC 8030 lets a push service refuse a body above 4096 octets.
RECORD_SIZE = 4096
#: RFC 8292: a token lives 24 hours at most; ours 12.
VAPID_LIFETIME_S = 12 * 3600
TTL_S = 24 * 3600
TEST_TTL_S = 60
TIMEOUT_S = 15.0

Outcome = Literal["delivered", "gone", "retry", "refused"]
Resolver = Callable[[str], Awaitable[list[str]]]


def b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def vapid_private_key(pem: str) -> ec.EllipticCurvePrivateKey:
    """The installation's VAPID key; `ValueError` for anything but a P-256 private key."""
    try:
        key = serialization.load_pem_private_key(pem.encode(), password=None)
    except (ValueError, TypeError) as error:
        raise ValueError("not a PEM private key") from error
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("not a P-256 private key")
    return key


def vapid_public_key(pem: str) -> str:
    """The `applicationServerKey` the browser takes: the uncompressed point, base64url."""
    return b64u(_point(vapid_private_key(pem).public_key()))


def generate_vapid_private_key() -> str:
    """A fresh P-256 key (PKCS#8 PEM): what `tranibor local init` writes in `secrets.env`."""
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


def valid_subscription_keys(p256dh: str, auth: str) -> bool:
    """`p256dh` is a point of P-256 and `auth` is 16 octets (ADR 0194 §1)."""
    try:
        point = unb64u(p256dh)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
        return len(unb64u(auth)) == 16
    except Exception:
        return False


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(
    plaintext: bytes,
    p256dh: bytes,
    auth: bytes,
    *,
    salt: bytes | None = None,
    sender_key: ec.EllipticCurvePrivateKey | None = None,
    pad_to: int | None = PADDED_TO,
    record_size: int = RECORD_SIZE,
) -> bytes:
    """The body of a Web Push message: RFC 8188 header, then one `aes128gcm` record of RFC 8291.

    `pad_to` makes the plaintext record (data, delimiter, zeros) that long; `None` adds the delimiter alone.
    """
    salt = salt if salt is not None else os.urandom(16)
    sender = sender_key if sender_key is not None else ec.generate_private_key(ec.SECP256R1())
    ua_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    as_public = _point(sender.public_key())
    secret = sender.exchange(ec.ECDH(), ua_public)
    key_info = b"WebPush: info\x00" + p256dh + as_public
    ikm = _hkdf(auth, secret, key_info, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    record = plaintext + b"\x02"
    if pad_to is not None:
        if len(record) > pad_to:
            raise ValueError(f"the payload is {len(plaintext)} octets: it does not fit in {pad_to}")
        record += b"\x00" * (pad_to - len(record))
    if len(record) + 16 > record_size:
        raise ValueError("the record is larger than the record size")
    header = salt + record_size.to_bytes(4, "big") + bytes([len(as_public)]) + as_public
    return header + AESGCM(cek).encrypt(nonce, record, None)


def vapid_header(pem: str, endpoint: str, subject: str, *, now: float | None = None) -> str:
    """RFC 8292's `Authorization` value: `aud` the endpoint's origin, `exp` 12 hours, `sub` the contact."""
    parts = urlsplit(endpoint)
    issued = int(now if now is not None else time.time())
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": issued + VAPID_LIFETIME_S, "sub": subject}
    key = vapid_private_key(pem)
    token = jwt.encode(claims, key, algorithm="ES256")
    return f"vapid t={token}, k={b64u(_point(key.public_key()))}"


def topic_of(kind: str, reference: str) -> str:
    """RFC 8030 `Topic`: at most 32 characters of the URL-safe alphabet; a digest, never the reference."""
    return b64u(hashlib.sha256(f"{kind}\x00{reference}".encode()).digest())[:32]


def endpoint_problem(endpoint: str) -> str | None:
    """What is wrong with an endpoint before any lookup, or `None` (ADR 0194 §1): `https`, port 443, no
    user-info, a host that is not an IP literal."""
    try:
        parts = urlsplit(endpoint)
        port = parts.port
        host = parts.hostname
    except ValueError:
        return "the endpoint is not an address"
    if parts.scheme != "https":
        return "the endpoint is not https"
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return "the endpoint carries user-info"
    if port not in (None, 443):
        return "the endpoint is not on port 443"
    if not host:
        return "the endpoint names no host"
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return None
    return "the endpoint is an IP address"


async def system_resolver(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


async def public_addresses(host: str, resolver: Resolver) -> list[str]:
    """The addresses of `host`, every one public; `ValueError` when it has none or any is not."""
    try:
        addresses = await resolver(host)
    except OSError:
        raise ValueError("the host does not resolve") from None
    if not addresses:
        raise ValueError("the host does not resolve")
    if any(is_private_address(address) for address in addresses):
        raise ValueError("the host resolves to a private address")
    return addresses


@dataclass(frozen=True, slots=True)
class PushSubscription:
    """What a browser's `PushSubscription` gives: the endpoint and the two keys."""

    endpoint: str
    p256dh: str
    auth: str


@dataclass(frozen=True, slots=True)
class PushResult:
    outcome: Outcome
    status: int | None = None
    #: The push service's host: what a log line may name (never the path, which is a capability).
    host: str = ""


class WebPushSender(Protocol):
    async def send(
        self, subscription: PushSubscription, payload: bytes, *, kind: str, reference: str, urgent: bool
    ) -> PushResult: ...


def classify(status: int) -> Outcome:
    """RFC 8030 §8: 201 delivered; 404 and 410 the subscription is gone; 429 and 5xx try later."""
    if status in (200, 201, 202):
        return "delivered"
    if status in (404, 410):
        return "gone"
    if status == 429 or status >= 500:
        return "retry"
    return "refused"


class HttpWebPushSender:
    """POSTs to the endpoint, to the address it checked, with no redirect followed (ADR 0194 §5).

    The URL carries the checked address; `Host` and the TLS server name carry the host, so a second DNS answer
    cannot send the call anywhere else. The relay is not on this path: nothing here knows it."""

    def __init__(
        self,
        vapid_key_pem: str,
        subject: str,
        *,
        resolver: Resolver = system_resolver,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = TIMEOUT_S,
    ) -> None:
        vapid_private_key(vapid_key_pem)
        self._pem = vapid_key_pem
        self._subject = subject
        self._resolver = resolver
        self._transport = transport
        self._timeout_s = timeout_s

    async def send(
        self, subscription: PushSubscription, payload: bytes, *, kind: str, reference: str, urgent: bool
    ) -> PushResult:
        problem = endpoint_problem(subscription.endpoint)
        parts = urlsplit(subscription.endpoint)
        host = parts.hostname or ""
        if problem is not None:
            return PushResult("refused", None, host)
        try:
            address = (await public_addresses(host, self._resolver))[0]
        except ValueError:
            return PushResult("refused", None, host)
        body = encrypt(payload, unb64u(subscription.p256dh), unb64u(subscription.auth))
        literal = f"[{address}]" if ":" in address else address
        url = f"https://{literal}{parts.path or '/'}" + (f"?{parts.query}" if parts.query else "")
        headers = {
            "Host": host,
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(TEST_TTL_S if kind == "test" else TTL_S),
            "Urgency": "high" if urgent else "normal",
            "Topic": topic_of(kind, reference),
            "Authorization": vapid_header(self._pem, subscription.endpoint, self._subject),
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout_s, follow_redirects=False
            ) as http:
                response = await http.post(
                    url, content=body, headers=headers, extensions={"sni_hostname": host}
                )
        except httpx.HTTPError:
            return PushResult("retry", None, host)
        return PushResult(classify(response.status_code), response.status_code, host)


@dataclass(slots=True)
class Sent:
    """One message the fake was handed, with the decrypted-free facts a test asserts on."""

    subscription: PushSubscription
    payload: bytes
    kind: str
    reference: str
    urgent: bool


@dataclass(slots=True)
class FakeWebPushSender:
    """Records what it would send; `answers` scripts the outcomes, one per call, `delivered` after them."""

    sent: list[Sent] = field(default_factory=list)
    answers: list[Any] = field(default_factory=list)

    async def send(
        self, subscription: PushSubscription, payload: bytes, *, kind: str, reference: str, urgent: bool
    ) -> PushResult:
        self.sent.append(Sent(subscription, payload, kind, reference, urgent))
        host = urlsplit(subscription.endpoint).hostname or ""
        if self.answers:
            status = int(self.answers.pop(0))
            return PushResult(classify(status), status, host)
        return PushResult("delivered", 201, host)
