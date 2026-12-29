# SPDX-License-Identifier: Apache-2.0
"""A person's phone and what it reports (`AppDeviceUpdate`, `AppDevice`, `AppPhoneEvents` of the contract,
S112-51)."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, ConfigDict, Field

from .base import Dto

#: What an app may ask a phone for: the keys of the manifest's `phone`.
PhoneAsk = Literal["messages", "missed_calls", "sends"]


class AppDeviceUpdate(Dto):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    messages: bool
    missed_calls: bool
    sends: bool
    app_version: str | None = Field(default=None, max_length=32)


class AppDevice(Dto):
    id: str
    name: str
    messages: bool
    missed_calls: bool
    sends: bool
    asked: list[PhoneAsk]


class AppPhoneEvent(Dto):
    """`number`, `name` and `text` are bounded by the service, not here: a number that is none is that
    event's refusal and a long text is cut, so that one event never holds a whole batch on the phone."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=8, max_length=80)
    kind: Literal["message", "missed_call"]
    #: E.164.
    number: str
    name: str | None = None
    text: str | None = None
    at: AwareDatetime


class AppPhoneEvents(Dto):
    model_config = ConfigDict(extra="forbid")

    events: list[AppPhoneEvent] = Field(min_length=1, max_length=50)


class AppPhoneEventReceipt(Dto):
    id: str
    outcome: Literal["opened", "appended", "duplicate", "refused"]
    #: Why it was refused: a code, never anything the event said.
    reason: str | None = None


class AppPhoneEventReceipts(Dto):
    items: list[AppPhoneEventReceipt]


class AppPhoneMessage(Dto):
    """A claimed message: what this phone sends now."""

    id: str
    to: str
    text: str
    lease_until: AwareDatetime


class AppPhoneMessages(Dto):
    items: list[AppPhoneMessage]


class AppPhoneMessageReport(Dto):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["sent", "failed"]
    #: The system's reason; never the text.
    detail: str | None = Field(default=None, max_length=200)
