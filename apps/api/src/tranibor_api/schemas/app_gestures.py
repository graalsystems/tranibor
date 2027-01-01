# SPDX-License-Identifier: Apache-2.0
"""What a person of an app sends and gets back when they act (`AppDecision`, `AppStart`, `AppUpload` of the
contract, S112-26)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import ConfigDict, Field

from .app_screens import AppCard
from .base import Dto


class AppDecision(Dto):
    model_config = ConfigDict(extra="forbid")

    screen: str = Field(max_length=63)
    block: str = Field(max_length=63)
    choice: str = Field(max_length=63)
    request_id: str = Field(max_length=64)
    #: The card's `seen`, as read.
    seen: str = Field(max_length=100)
    values: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = Field(default=None, max_length=2000)
    attested: bool = False
    #: Who drew the screen the person pressed on; recorded.
    drawn_by: Literal["blocks", "page"] = "blocks"


class AppDecisionReceipt(Dto):
    card: AppCard


class AppStart(Dto):
    model_config = ConfigDict(extra="forbid")

    screen: str = Field(max_length=63)
    block: str = Field(max_length=63)
    values: dict[str, Any]
    uploads: list[str] = Field(default_factory=list, max_length=10)


class AppStarted(Dto):
    item: str
    done: str | None = None
    #: A screen of the caller's role where the work item appears; None: none.
    screen: str | None = None


class AppUpload(Dto):
    id: str
    name: str
    media_type: str
    bytes: int
    expires_at: datetime
