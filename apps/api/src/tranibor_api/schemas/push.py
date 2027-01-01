# SPDX-License-Identifier: Apache-2.0
"""Web Push (S89-45, ADR 0194 §1): a person's devices, as the console and the Android app register them."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .base import Dto

PushKind = Literal[
    "human_step",
    "governed_action",
    "conversation_action",
    "launch",
    "event_proposal",
    "several",
    "runner_waiting",
    "app_decisions",
    "phone_outbox",
    "test",
]
#: What a device may ask to be told: the kinds that come from `/me/pending`, and the runners that wait.
WANTED_KINDS = (
    "human_step",
    "governed_action",
    "conversation_action",
    "launch",
    "event_proposal",
    "runner_waiting",
    "app_decisions",
    "phone_outbox",
)


class PushKeys(Dto):
    p256dh: str = Field(min_length=1, max_length=128)
    auth: str = Field(min_length=1, max_length=64)


class PushSubscriptionCreate(Dto):
    """The browser's `PushSubscription` (`endpoint`, `keys`), a name for the device and the kinds it wants."""

    endpoint: str = Field(min_length=1, max_length=2048)
    keys: PushKeys
    device_name: str = Field(min_length=1, max_length=80)
    kinds: list[
        Literal[
            "human_step",
            "governed_action",
            "conversation_action",
            "launch",
            "event_proposal",
            "runner_waiting",
            "app_decisions",
            "phone_outbox",
        ]
    ] = Field(default_factory=list, max_length=len(WANTED_KINDS))


class PushSubscriptionDevice(Dto):
    """A device, with no endpoint path and no key: they are never returned after creation."""

    id: str
    device_name: str
    host: str
    kinds: list[str]
    created_at: datetime
    confirmed_at: datetime
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_failure: str | None = None
    current: bool = False


class PushSubscriptionList(Dto):
    items: list[PushSubscriptionDevice]


class AppPushSubscriptions(Dto):
    """A person's devices of one app, and the key a browser subscribes with; `None`: notices are off."""

    public_key: str | None
    items: list[PushSubscriptionDevice]


class VapidPublicKey(Dto):
    """The installation's `applicationServerKey`: the uncompressed P-256 point, base64url."""

    key: str
