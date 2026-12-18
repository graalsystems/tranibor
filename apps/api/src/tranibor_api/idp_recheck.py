# SPDX-License-Identifier: Apache-2.0
"""How long the identity provider's word on a person holds (ADR 0321, finding #1146).

A sign-in through the identity provider is the only moment the platform learns that the person still exists
there and what their groups are (ADR 0100): it re-reads them and stamps `users.idp_checked_at`. Between two
sign-ins, a session or a personal API token resolves to what the database stored. A person removed at the IdP
who never signs in again would keep their open sessions and their tokens until these expire, or forever for a
token without an expiry.

So a credential of a person the IdP vouched for holds only while that word is recent enough:

- a session (the console's cookie, a CLI or editor session, a paired phone) while `idp_checked_at` is at most
  `session_idp_max_age_s` old;
- a personal API token (the REST API, the MCP and A2A doors) while it is at most `api_token_idp_max_age_days`
  old.

Past it, the request is refused with 401 and the `code` `idp_sign_in_required`: signing in at the IdP again,
which re-checks the person and their groups, makes the same session or token hold again. A setting of 0 turns
its limit off. Not concerned: a machine account (`is_service`, ADR 0131, its tokens expire within 365 days)
and a person never signed in through a sign-in protocol (`idp_checked_at` null: a personal installation's
owner, who signs in with an owner ticket or a passkey)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tranibor_core import utcnow

from .config import Settings
from .db.models import User
from .errors import ApiError
from .logging import get_logger

logger = get_logger(__name__)

#: The `code` of the refusal: what to do, the same for a session and a token.
IDP_SIGN_IN_REQUIRED = "idp_sign_in_required"


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _too_old(user: User, limit: timedelta) -> bool:
    if user.is_service or user.idp_checked_at is None or limit <= timedelta(0):
        return False
    return utcnow() - _aware(user.idp_checked_at) > limit


def _since(user: User) -> str:
    checked = user.idp_checked_at
    return _aware(checked).isoformat(timespec="seconds") if checked is not None else "never"


def session_too_old(user: User, settings: Settings) -> str | None:
    """Why a session of `user` no longer holds, or `None` when it does."""
    if not _too_old(user, timedelta(seconds=settings.session_idp_max_age_s)):
        return None
    return (
        f"your identity provider last confirmed this account at {_since(user)}, more than "
        f"{settings.session_idp_max_age_s} s ago: sign in again to keep this session"
    )


def token_too_old(user: User, settings: Settings) -> str | None:
    """Why a personal API token of `user` no longer holds, or `None` when it does."""
    if not _too_old(user, timedelta(days=settings.api_token_idp_max_age_days)):
        return None
    return (
        f"this token's owner last signed in through the identity provider at {_since(user)}, more than "
        f"{settings.api_token_idp_max_age_days} days ago: it holds again once they sign in to the console"
    )


def refusal(reason: str, user: User, credential: str) -> ApiError:
    """The 401 of a credential whose IdP word is too old, with its `code`."""
    logger.info("auth.idp_recheck.refused", user=user.id, credential=credential)
    return ApiError(401, "Not authenticated", reason, extra={"code": IDP_SIGN_IN_REQUIRED})


def check_session(user: User, settings: Settings, credential: str) -> None:
    """Refuse a session of `user` whose IdP word is too old."""
    reason = session_too_old(user, settings)
    if reason is not None:
        raise refusal(reason, user, credential)


def check_token(user: User, settings: Settings) -> None:
    """Refuse a personal API token of `user` whose IdP word is too old."""
    reason = token_too_old(user, settings)
    if reason is not None:
        raise refusal(reason, user, "api_token")


def stamp(user: User) -> None:
    """A sign-in re-read the person and their groups: their sessions and tokens hold from now."""
    user.idp_checked_at = utcnow()
