# SPDX-License-Identifier: Apache-2.0
"""Does the server of a connector enforce identity? Asked before it is opened to Ask (S63-131, ADR 0286).

ADR 0282 lets Ask offer every operation of an opened connector because the service that exposes the MCP
server applies the person's own rights. That only holds if the server refuses a caller it cannot identify.
Before a connector goes from closed to open, the platform lists the server's tools three times:

1. with no `Authorization` header;
2. with a forged token: a JWT-shaped string (RS256 header, `iss` the organisation's issuer, `aud` the
   connector's audience, five minutes to live) whose signature is random bytes, so no identity provider
   issued it and no key verifies it;
3. the same with `alg: none` and no signature.

A real token of a person or of an administrator is NEVER sent: it would hand a live credential to the server
under test (a confused deputy, replayable elsewhere). Nothing but `initialize` and `tools/list` is asked: no
`tools/call`, ever. A refusal is an HTTP 401 or 403, or a JSON-RPC error. A listing with a tool at least means
the server does not enforce identity; an empty listing proves nothing and passes, with a note. A server that
cannot be asked (network, timeout, 5xx, an unreadable answer) is `ProbeFailure`: the caller does not open.

A plugin's server is asked at its own Service, whose token it expects from the platform on every call: a
request without that token is what it must refuse (S63-180).
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any, Final, Literal

from ..config import Settings
from .identity_exchange import exchange_audience
from .mcp_probe import list_tools_with

Reason = Literal["unauthenticated_listing", "forged_token_accepted", "foreign_audience_accepted"]

#: What each attempt is called in the audit (what was sent, never the token).
NO_CREDENTIAL: Final = "no_credential"
FORGED_RS256: Final = "forged_rs256"
FORGED_NONE: Final = "forged_alg_none"

#: How long a forged token claims to live.
FORGED_TTL_S: Final = 300


@dataclass(frozen=True, slots=True)
class IdentityVerdict:
    """The outcome of the probe. `reason` is set when the server does not enforce identity."""

    reason: Reason | None
    #: the attempts made, each with the HTTP status or JSON-RPC code that came back
    attempts: tuple[tuple[str, int | None], ...]
    #: said when the probe proved nothing (an empty listing)
    note: str | None = None

    @property
    def enforced(self) -> bool:
        return self.reason is None


def _part(value: dict[str, Any] | bytes) -> str:
    raw = value if isinstance(value, bytes) else json.dumps(value, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def forged_token(issuer: str, audience: str, *, signed: bool = True, now: float | None = None) -> str:
    """A token shaped like the identity provider's, issued by nobody: the signature is random (`signed`), or
    absent and the algorithm `none`. It names no person (`sub` is the probe)."""
    issued = int(time.time() if now is None else now)
    claims = {
        "iss": issuer,
        "aud": audience,
        "sub": "tranibor-identity-probe",
        "iat": issued,
        "exp": issued + FORGED_TTL_S,
        "jti": secrets.token_hex(8),
    }
    header = {"alg": "RS256" if signed else "none", "typ": "JWT"}
    signature = _part(os.urandom(256)) if signed else ""
    return f"{_part(header)}.{_part(claims)}.{signature}"


async def check_identity(
    connector: Any, settings: Settings, *, url: str, timeout_s: float = 10
) -> IdentityVerdict:
    """Asks the server the way the module's docstring says; raises `ProbeFailure` or `EgressNeeded` when it
    cannot be asked. The caller holds the egress scope and the platform network rules."""
    audience = exchange_audience(connector) or url
    attempts: list[tuple[str, int | None]] = []
    empty = False
    for sent, token in (
        (NO_CREDENTIAL, ""),
        (FORGED_RS256, forged_token(settings.oidc_issuer, audience)),
        (FORGED_NONE, forged_token(settings.oidc_issuer, audience, signed=False)),
    ):
        listing = await list_tools_with(
            url, settings, token=token, timeout_s=timeout_s, plugin_server=connector.plugin_server is not None
        )
        attempts.append((sent, listing.status))
        if listing.refused:
            continue
        if listing.tools:
            reason: Reason = "unauthenticated_listing" if sent == NO_CREDENTIAL else "forged_token_accepted"
            return IdentityVerdict(reason, tuple(attempts))
        empty = True
    note = "the server listed no tool to a request without a person: nothing to check" if empty else None
    return IdentityVerdict(None, tuple(attempts), note)
