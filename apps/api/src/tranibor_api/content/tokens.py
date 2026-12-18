# SPDX-License-Identifier: Apache-2.0
"""The token of a page's address (ADR 0301 point 6): which revision it opens, for whom and until when.

Sealed, not only signed: a page reads its own address, and so does whoever it sends it to, so what the token
says (the person, their session, the artifact, the console's origin) is encrypted, AES-256-GCM under a key
derived from the session secret for this one purpose. No cookie and no other signed value of the platform is
accepted here, nor this one there; the previous session secret still opens what it sealed, as it does for a
session. The token says what was decided when the address was asked for, and decides nothing by itself:
whoever serves the page asks again whether all of it still holds (`services.artifact_pages.resolve`).
"""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import asdict, dataclass, fields
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ..config import Settings

PURPOSE = b"tranibor/artifact-page/v1"
_NONCE = 12
TTL_S = 300
#: What holds the revision: a person's artifact (`holder_id` is its head), or a work item.
HEAD = "head"
WORK_ITEM = "item"


@dataclass(frozen=True, slots=True)
class PageToken:
    user_id: str
    #: The browser session (`user_sessions`) the address was asked from; the address ends with it.
    session_id: str
    holder: str
    holder_id: str
    #: The artifact's name in its work item; empty for a person's, whose head names it.
    name: str
    version: int
    digest: str
    #: The console's origin the person is on: the only one that may frame the shell.
    console: str


def _cipher(secret: str) -> AESGCM:
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=PURPOSE).derive(secret.encode()))


def _sealed(claims: dict[str, Any], settings: Settings) -> str:
    nonce = os.urandom(_NONCE)
    sealed = _cipher(settings.session_secret).encrypt(nonce, json.dumps(claims).encode(), PURPOSE)
    return base64.urlsafe_b64encode(nonce + sealed).decode().rstrip("=")


def _unsealed(token: str, settings: Settings) -> dict[str, Any] | None:
    try:
        raw = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
    except ValueError:
        return None
    # Never an empty key: it is one anyone can seal with.
    for secret in filter(None, (settings.session_secret, settings.session_secret_previous)):
        try:
            claims: dict[str, Any] = json.loads(_cipher(secret).decrypt(raw[:_NONCE], raw[_NONCE:], PURPOSE))
        except (InvalidTag, ValueError):
            continue
        return claims
    return None


def mint(page: PageToken, settings: Settings) -> tuple[str, int]:
    """The token, and the second (epoch) it stops opening anything."""
    expires = int(time.time()) + TTL_S
    return _sealed({**asdict(page), "exp": expires}, settings), expires


def read(token: str, settings: Settings) -> PageToken | None:
    """What an unexpired token sealed for this purpose says; `None` for anything else."""
    claims = _unsealed(token, settings)
    if claims is None or claims.get("exp", 0) < time.time():
        return None
    said: dict[str, Any] = {field.name: claims.get(field.name) for field in fields(PageToken)}
    return None if None in said.values() else PageToken(**said)
