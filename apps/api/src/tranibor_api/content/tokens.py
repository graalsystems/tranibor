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
#: A server's own interface (ADR 0353): sealed under a key of its own, so neither address opens the other.
INTERFACE_PURPOSE = b"tranibor/mcp-interface/v1"
#: A partner's page of an app (S112-40): its own key, and a prefix by which the resolver knows it without
#: trying the others.
APP_PAGE_PURPOSE = b"tranibor/app-page/v1"
APP_PAGE_PREFIX = "app."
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


@dataclass(frozen=True, slots=True)
class InterfaceToken:
    """The interface of a call kept in a discussion (`services.conversation_interfaces`)."""

    user_id: str
    session_id: str
    interface_id: str
    #: The page's bytes, as the server gave them when the address was asked for.
    digest: str
    #: The domains the server asked for them, by what for: what it gets is decided when the page is served.
    asked: dict[str, list[str]]
    console: str


@dataclass(frozen=True, slots=True)
class AppPageToken:
    """One screen's page of one installation, for one person's session (`services.apps.pages`)."""

    org_id: str
    installation_id: str
    user_id: str
    #: The session (`user_sessions`) the address was asked from, the app's or the console's.
    session_id: str
    #: The plugin version the installation pinned when the address was asked for.
    digest: str
    screen: str
    console: str


def _cipher(secret: str, purpose: bytes) -> AESGCM:
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=purpose).derive(secret.encode()))


def _sealed(claims: dict[str, Any], settings: Settings, purpose: bytes = PURPOSE) -> str:
    nonce = os.urandom(_NONCE)
    sealed = _cipher(settings.session_secret, purpose).encrypt(nonce, json.dumps(claims).encode(), purpose)
    return base64.urlsafe_b64encode(nonce + sealed).decode().rstrip("=")


def _unsealed(token: str, settings: Settings, purpose: bytes) -> dict[str, Any] | None:
    try:
        raw = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
    except ValueError:
        return None
    # Never an empty key: it is one anyone can seal with.
    for secret in filter(None, (settings.session_secret, settings.session_secret_previous)):
        try:
            opened = _cipher(secret, purpose).decrypt(raw[:_NONCE], raw[_NONCE:], purpose)
            claims: dict[str, Any] = json.loads(opened)
        except (InvalidTag, ValueError):
            continue
        return claims
    return None


def mint(page: PageToken, settings: Settings) -> tuple[str, int]:
    """The token, and the second (epoch) it stops opening anything."""
    expires = int(time.time()) + TTL_S
    return _sealed({**asdict(page), "exp": expires}, settings, PURPOSE), expires


def read(token: str, settings: Settings) -> PageToken | None:
    """What an unexpired token sealed for this purpose says; `None` for anything else."""
    claims = _unsealed(token, settings, PURPOSE)
    if claims is None or claims.get("exp", 0) < time.time():
        return None
    said: dict[str, Any] = {field.name: claims.get(field.name) for field in fields(PageToken)}
    return None if None in said.values() else PageToken(**said)


def mint_interface(interface: InterfaceToken, settings: Settings) -> tuple[str, int]:
    """The token of an interface's address, and the second (epoch) it stops opening anything."""
    expires = int(time.time()) + TTL_S
    return _sealed({**asdict(interface), "exp": expires}, settings, INTERFACE_PURPOSE), expires


def read_interface(token: str, settings: Settings) -> InterfaceToken | None:
    claims = _unsealed(token, settings, INTERFACE_PURPOSE)
    if claims is None or claims.get("exp", 0) < time.time():
        return None
    said: dict[str, Any] = {field.name: claims.get(field.name) for field in fields(InterfaceToken)}
    return None if None in said.values() else InterfaceToken(**said)


def mint_app_page(page: AppPageToken, settings: Settings) -> tuple[str, int]:
    """The token of an app page's address, and the second (epoch) it stops opening anything."""
    expires = int(time.time()) + TTL_S
    return APP_PAGE_PREFIX + _sealed({**asdict(page), "exp": expires}, settings, APP_PAGE_PURPOSE), expires


def read_app_page(token: str, settings: Settings) -> AppPageToken | None:
    if not token.startswith(APP_PAGE_PREFIX):
        return None
    claims = _unsealed(token.removeprefix(APP_PAGE_PREFIX), settings, APP_PAGE_PURPOSE)
    if claims is None or claims.get("exp", 0) < time.time():
        return None
    said: dict[str, Any] = {field.name: claims.get(field.name) for field in fields(AppPageToken)}
    return None if None in said.values() else AppPageToken(**said)
