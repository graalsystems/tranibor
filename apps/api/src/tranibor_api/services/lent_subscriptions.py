# SPDX-License-Identifier: Apache-2.0
"""The model subscription a person lends to the platform's executors, for their own runs (ADR 0297).

A person runs the vendor's own sign-in on a machine of theirs (`claude setup-token`) and pastes what it
printed in their account. The value is sealed by the secret store under the person's own name
(`user/<user id>/subscription/<provider>`, `secret_store.lent_subscription_name`), by the one write that
takes a subscription shape (`put_lent_subscription`), and no route reads it back.

Two readers, both on the workers' side: placement asks which providers a run's work owner lent
(`lent_providers`, the store's metadata, never a value), and the activity that starts a run opens the token
of that run's work owner (`token_for`). Never the initiator's, never another member's, never a project's.

Off unless the operator turns it on (`TRANIBOR_LENT_SUBSCRIPTIONS`): nothing can be lent, `lent_providers` is
empty and `token_for` is None. A token sealed while it was on stays its owner's to see and to withdraw.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.redaction import remember_secret
from tranibor_core.secrets import SecretNotFound
from tranibor_core.subscription_credentials import LENT_TOKEN_SHAPES

from ..audit import record
from ..config import get_settings
from ..db.models import Organization
from ..errors import ApiError, conflict, not_found, unprocessable
from ..rbac import Principal
from ..secret_store import (
    NotALentSubscription,
    SecretStoreUnavailable,
    get_secret_store,
    lent_subscription_name,
)

#: The providers whose token a person may lend, in the order the account page shows them.
PROVIDERS: Final[tuple[str, ...]] = tuple(LENT_TOKEN_SHAPES)
#: The most a pasted value may be, before its shape is read: a token, never a document.
MAX_VALUE: Final = 4096
#: A person's session must be younger than this to lend a subscription (ADR 0297 §3).
FRESH_MINUTES: Final = 15


@dataclass(frozen=True, slots=True)
class LentState:
    """What a person is told of a subscription of theirs: whether it is lent and since when. Never a value."""

    provider: str
    lent: bool
    updated_at: datetime | None = None


def served() -> bool:
    """Whether this deployment lets a person lend a subscription (`TRANIBOR_LENT_SUBSCRIPTIONS`)."""
    return bool(get_settings().lent_subscriptions)


def require_served() -> None:
    """404 where the operator did not turn it on: the routes are not there."""
    if not served():
        raise ApiError(
            404,
            "Not Found",
            "lending a subscription to the platform's executors is not served on this deployment "
            "(`TRANIBOR_LENT_SUBSCRIPTIONS`)",
        )


def _known(provider: str) -> str:
    if provider not in PROVIDERS:
        raise not_found("Subscription provider", provider)
    return provider


async def _own_organisation(session: AsyncSession, principal: Principal, org: str) -> Organization:
    from .organisations import organisation_by_slug

    if org not in principal.org_roles:
        raise not_found("Organisation", org)
    return await organisation_by_slug(session, org)


async def _states(session: AsyncSession, org_id: str, user_id: str) -> list[LentState]:
    names = {provider: lent_subscription_name(user_id, provider) for provider in PROVIDERS}
    metas = await get_secret_store().meta(session, org_id, list(names.values()))
    return [
        LentState(provider, name in metas, metas[name].rotated_at if name in metas else None)
        for provider, name in names.items()
    ]


async def mine(session: AsyncSession, principal: Principal, org: str) -> list[LentState]:
    """Each provider, and whether the caller lent their subscription of it in this organisation. Switched
    off, only those still sealed, which the caller may withdraw; 404 when there is none."""
    organisation = await _own_organisation(session, principal, org)
    states = await _states(session, organisation.id, principal.user_id)
    if served():
        return states
    kept = [state for state in states if state.lent]
    if not kept:
        require_served()
    return kept


async def lend(session: AsyncSession, principal: Principal, org: str, provider: str, value: str) -> LentState:
    """The caller lends, or replaces, their own token. Sealed, audited by provider, never returned."""
    organisation = await _own_organisation(session, principal, org)
    _known(provider)
    if len(value) > MAX_VALUE:
        raise unprocessable(f"a subscription token is at most {MAX_VALUE} characters")
    store = get_secret_store()
    seal = getattr(store, "put_lent_subscription", None)
    if seal is None:
        raise conflict("this deployment's secret store cannot hold a lent subscription")
    try:
        meta = await seal(session, organisation.id, principal.user_id, provider, value)
    except NotALentSubscription as refusal:
        raise unprocessable(str(refusal)) from None
    except SecretStoreUnavailable:
        raise conflict("no secrets key is configured: a subscription cannot be sealed") from None
    remember_secret(value)
    await record(
        session,
        principal,
        "subscription.lent",
        org_id=organisation.id,
        target_type="user",
        target_id=principal.user_id,
        provider=provider,
        version=meta.version,
    )
    return LentState(provider, True, meta.rotated_at)


async def withdraw(session: AsyncSession, principal: Principal, org: str, provider: str) -> None:
    """The caller takes their token back: no later run starts on it. Withdrawing what is not lent is a 404.
    Never refused because the switch is off: the sealed token is still there, and still theirs."""
    organisation = await _own_organisation(session, principal, org)
    name = lent_subscription_name(principal.user_id, _known(provider))
    if not await get_secret_store().delete(session, organisation.id, name):
        require_served()
        raise not_found("Lent subscription", provider)
    await record(
        session,
        principal,
        "subscription.withdrawn",
        org_id=organisation.id,
        target_type="user",
        target_id=principal.user_id,
        provider=provider,
    )


async def lent_providers(session: AsyncSession, org_id: str, user_id: str | None) -> frozenset[str]:
    """The providers `user_id` lent a subscription of in this organisation, for placement: the store's
    metadata, never a value. Empty for nobody, and where the deployment does not serve it."""
    if not user_id or not served():
        return frozenset()
    return frozenset(state.provider for state in await _states(session, org_id, user_id) if state.lent)


async def token_for(
    session: AsyncSession, org_id: str, user_id: str | None, provider: str | None
) -> str | None:
    """The token `user_id` lent for `provider`, opened for the start of one of their own runs (ADR 0297 §5):
    the only read of the value. None when the deployment does not serve it, for nobody, for an unknown
    provider, when nothing is lent or when it cannot be opened; the caller then starts nothing on it."""
    if not user_id or provider not in PROVIDERS or not served():
        return None
    name = lent_subscription_name(user_id, provider)
    try:
        value = (await get_secret_store().get_many(session, org_id, [name])).get(name)
    except SecretNotFound:
        return None
    if value:
        remember_secret(value)
    return value or None


__all__ = [
    "FRESH_MINUTES",
    "MAX_VALUE",
    "PROVIDERS",
    "LentState",
    "lend",
    "lent_providers",
    "mine",
    "require_served",
    "served",
    "token_for",
    "withdraw",
]
