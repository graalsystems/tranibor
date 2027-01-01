# SPDX-License-Identifier: Apache-2.0
"""The discussion with the assistant of an app (`AppConversation` of the contract, S112-46)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .app_screens import AppCard
from .base import Dto, absent


class AppConversationStart(Dto):
    screen: str
    block: str


class AppMessage(Dto):
    text: str = Field(min_length=1, max_length=8000)


class AppProposedCard(Dto):
    screen: str
    block: str
    card: AppCard


class AppConversationMessage(Dto):
    role: Literal["person", "assistant"]
    text: str
    at: datetime
    cards: list[AppProposedCard] | None = Field(None, exclude_if=absent)


class AppConversation(Dto):
    id: str
    answering: bool
    messages: list[AppConversationMessage]
