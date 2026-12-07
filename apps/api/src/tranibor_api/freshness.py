# SPDX-License-Identifier: Apache-2.0
"""A decision demands a RECENT authentication (ADR 0030, ADR 0035).

Approving a write to the directory, a workstation order, the cut-off of a badge: the session must
be fresh, otherwise a workstation left open would approve in place of its owner. The 401 carries
`step_up_required` and the re-authentication path: the console sends the user there, then back.
It is the same format as the decision of an action, which the console already follows.

The path names the way to authenticate again where the request came from (ADR 0242 §4): the identity
provider's re-authentication, except on a personal installation, which has none: a new owner ticket on its
loopback door, a passkey on its relay door (`reauth_for`).
"""

from __future__ import annotations

import time
from typing import Any

from .errors import ApiError

REAUTH = "GET /api/v1/auth/login?reauth=1"
#: How the owner signs in again on a personal installation's loopback door: a new owner ticket, never the
#: identity provider's re-authentication, which a personal installation does not have (ADR 0242 §4).
OWNER_REAUTH = "tranibor local open"
#: How the owner re-authenticates on its relay door: a passkey assertion (`signInWithPasskey`, ADR 0242 §4).
PASSKEY_REAUTH = "POST /api/v1/auth/passkey"
#: A personal installation's doors, and the way each one authenticates again.
DOOR_REAUTH = {"loopback": OWNER_REAUTH, "relay": PASSKEY_REAUTH}


def reauth_for(principal: Any) -> str:
    """How a step-up tells `principal` to authenticate again: its door's way, else the identity provider's.

    The door is the one the session's cookie was issued on, which is the request's
    (`doors.read_session_cookie` reads a cookie on its own door only)."""
    door = getattr(principal, "door", None)
    return DOOR_REAUTH.get(door, REAUTH) if isinstance(door, str) else REAUTH


def authentication_age(principal: Any, now: float | None = None) -> int | None:
    """In seconds; `None` for an API token or a session without an authentication date."""
    authenticated_at = getattr(principal, "authenticated_at", None)
    if authenticated_at is None:
        return None
    return int(now if now is not None else time.time()) - int(authenticated_at)


def require_fresh_authentication(
    principal: Any,
    minutes: int,
    now: float | None = None,
    *,
    gesture: str = "this decision",
    reauth: str | None = None,
) -> int:
    """Returns the age of the authentication; 401 `step_up_required` beyond `minutes`. `gesture` names
    what asks for it, as the problem's sentence says it ("approving an instance", S65-24). `reauth` is the way
    to sign in again the answer names: by default the request's door's (`reauth_for`, ADR 0242 §4)."""
    reauth = reauth or reauth_for(principal)
    age = authentication_age(principal, now)
    if age is None or age > minutes * 60:
        since = "an unknown time" if age is None else f"{age // 60} min"
        raise ApiError(
            401,
            "Authentication too old",
            f"{gesture} needs an authentication less than {minutes} min old; yours is {since} old",
            errors=[{"error": "step_up_required", "reauth": reauth}],
        )
    return age
