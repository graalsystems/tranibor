# SPDX-License-Identifier: Apache-2.0
"""What a person of an app reads (`AppScreen`, `AppCard`, `MyApp` of the contract, S112-25). An optional
field with no value is left out of the answer: the contract gives `amount`, `badge` or `start` no `null`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .base import Dto, absent

Format = Literal["text", "number", "money", "date", "datetime", "phone", "email"]
Tone = Literal["neutral", "info", "ok", "warn", "danger"]


def _optional(default: Any = None) -> Any:
    return Field(default, exclude_if=absent)


class AppValue(Dto):
    value: str | int | float | None
    format: Format


class AppLine(Dto):
    label: str
    value: AppValue


class AppFile(Dto):
    id: str
    name: str
    media_type: str
    bytes: int


class AppBadge(Dto):
    label: str
    tone: Tone


class AppReceivedMessage(Dto):
    at: datetime
    text: str
    via: Literal["message", "call", "mail", "event"]
    sender: str | None = _optional()


class AppChoice(Dto):
    id: str
    label: str
    tone: Literal["primary", "quiet", "danger"]
    needs_reason: bool
    confirm: str | None = _optional()
    done: str | None = _optional()
    form: dict[str, Any] | None = _optional()
    values: dict[str, Any] | None = _optional()
    attest: str | None = _optional()


class AppDelivery(Dto):
    """What became of the message a decision on a card let leave by the person's phone (S112-52)."""

    state: Literal["queued", "sending", "sent", "failed", "expired", "in_doubt"]
    detail: str | None = _optional()


class AppCard(Dto):
    item: str
    title: str
    status: Literal["waiting", "working", "done", "stopped"]
    seen: str
    held: bool = False
    subtitle: str | None = _optional()
    amount: AppValue | None = _optional()
    date: str | None = _optional()
    text: str | None = _optional()
    phone: str | None = _optional()
    email: str | None = _optional()
    badge: AppBadge | None = _optional()
    lines: list[AppLine] = Field(default_factory=list)
    documents: list[AppFile] = Field(default_factory=list)
    photos: list[AppFile] = Field(default_factory=list)
    messages: list[AppReceivedMessage] | None = _optional()
    delivery: AppDelivery | None = _optional()
    request_id: str | None = _optional()
    choices: list[AppChoice] = Field(default_factory=list)


class AppAssistant(Dto):
    name: str
    welcome: str | None = _optional()


class AppStartForm(Dto):
    label: str
    form: dict[str, Any]
    photos: int
    dictate: str | None = _optional()
    done: str | None = _optional()


class AppBlock(Dto):
    id: str
    type: Literal["text", "total", "decisions", "list", "agenda", "start", "conversation"]
    title: str | None = _optional()
    help: str | None = _optional()
    empty: str | None = _optional()
    text: str | None = _optional()
    opens: str | None = _optional()
    value: AppValue | None = _optional()
    partial: bool = False
    cards: list[AppCard] | None = _optional()
    next_cursor: str | None = _optional()
    all_at_once: bool = False
    start: AppStartForm | None = _optional()
    assistant: AppAssistant | None = _optional()
    unavailable: str | None = _optional()


class AppScreen(Dto):
    id: str
    title: str
    read_at: datetime
    blocks: list[AppBlock]


class AppLook(Dto):
    colour: str | None = _optional()
    logo: str | None = _optional()


class MyAppScreen(Dto):
    id: str
    title: str
    tab: bool
    page: bool
    waiting: int
    icon: str | None = _optional()


class MyApp(Dto):
    org: str
    slug: str
    name: str
    customer: str
    partner: str
    language: Literal["en", "fr"]
    currency: str
    time_zone: str
    version: str
    digest: str
    role: str
    screens: list[MyAppScreen]
    features: list[Literal["transcription", "phone", "pages", "push"]]
    look: AppLook | None = _optional()
