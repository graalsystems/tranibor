# SPDX-License-Identifier: Apache-2.0
"""The chat door's answers (S89-64, ADR 0267 §5): to a vendor, so they say almost nothing."""

from __future__ import annotations

from typing import Literal

from .base import Dto


class ChatDoorAck(Dto):
    """What the door did with one delivery: `accepted` (addressed and journaled), `duplicate` (a replay of an
    event it already processed), `ignored` (not an event it routes). Never the event."""

    status: Literal["accepted", "duplicate", "ignored"]


class ChatChallenge(Dto):
    """The answer to a vendor's URL verification, once its request is signed."""

    challenge: str
