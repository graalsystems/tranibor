# SPDX-License-Identifier: Apache-2.0
"""What `tranibor local init` generates: every secret of `secrets.env` and the owner key (ADR 0242 §4, §7).

Each variable of the bundle's `x-secrets-env.required` has a generator here, in the shape the platform
reads it in (`tranibor_api.config`, `tranibor_core.temporal_connection`, ADR 0194); a variable without one
stops `init`, so a bundle that grows a secret cannot ship a CLI that leaves it empty.
"""

from __future__ import annotations

import base64
import secrets
import string
from collections.abc import Callable

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from tranibor_core.owner_ticket import generate_owner_key_pair

_ALNUM = string.ascii_letters + string.digits


def _b64_key(prefix: str) -> str:
    return f"{prefix}:{base64.b64encode(secrets.token_bytes(32)).decode()}"


def _ec_pem() -> str:
    """A P-256 key, PKCS#8 PEM: the run tokens' ES256 key and the VAPID key (ADR 0194)."""
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


def _ed25519_pem() -> str:
    """The outposts' door signing key: Ed25519, PKCS#8 PEM (its public half is what a runner pins)."""
    return generate_owner_key_pair()[0].decode()


def _alnum(length: int) -> str:
    return "".join(secrets.choice(_ALNUM) for _ in range(length))


GENERATORS: dict[str, Callable[[], str]] = {
    "TRANIBOR_SESSION_SECRET": lambda: secrets.token_urlsafe(48),
    "TRANIBOR_DB_SUPERUSER_PASSWORD": lambda: secrets.token_urlsafe(32),
    "TRANIBOR_DB_APP_PASSWORD": lambda: secrets.token_urlsafe(32),
    "TRANIBOR_DB_TEMPORAL_PASSWORD": lambda: secrets.token_urlsafe(32),
    "TRANIBOR_DB_LITELLM_PASSWORD": lambda: secrets.token_urlsafe(32),
    "TRANIBOR_SECRETS_KEKS": lambda: _b64_key("k1"),
    "TRANIBOR_TEMPORAL_CODEC_KEYS": lambda: _b64_key("k1"),
    "TRANIBOR_RUN_TOKEN_PRIVATE_KEY": _ec_pem,
    "TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY": _ed25519_pem,
    "TRANIBOR_EGRESS_REPORT_KEY": lambda: secrets.token_urlsafe(32),
    # LiteLLM wants its master key to start with `sk-`.
    "TRANIBOR_GATEWAY_MASTER_KEY": lambda: "sk-" + secrets.token_urlsafe(32),
    "TRANIBOR_OBJECT_STORE_ACCESS_KEY": lambda: _alnum(20),
    "TRANIBOR_OBJECT_STORE_SECRET_KEY": lambda: _alnum(40),
    "TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY": _ec_pem,
}


def generate(required: list[str]) -> dict[str, str]:
    """A value for each required variable, in order; `ValueError` naming those with no generator."""
    missing = [name for name in required if name not in GENERATORS]
    if missing:
        raise ValueError(
            f"this CLI cannot generate {', '.join(missing)}, which its bundle's secrets.env lists"
        )
    return {name: GENERATORS[name]() for name in required}


def owner_key_pair() -> tuple[str, str]:
    """`(private PEM, public PEM)` of the owner key."""
    private, public = generate_owner_key_pair()
    return private.decode(), public.decode()
