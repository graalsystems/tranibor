# SPDX-License-Identifier: Apache-2.0
"""A person's lent model subscription (ADR 0297): what the routes say. Never a value."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from .base import Dto


class LentSubscriptionValue(Dto):
    """What the person pastes: sealed at rest, never returned. Left out of the model's representation, so
    nothing that prints the body prints the token."""

    value: str = Field(min_length=1, max_length=4096, repr=False)


class MyLentSubscription(Dto):
    provider: str
    #: Whether the caller lent one in this organisation.
    lent: bool
    updated_at: datetime | None = None


class MyLentSubscriptionList(Dto):
    #: Whether a subscription can be lent here now; false: what is listed can only be withdrawn.
    open: bool
    items: list[MyLentSubscription]
