# SPDX-License-Identifier: Apache-2.0
"""A person's order of notice channels (S89-71, ADR 0246 section 4)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from .base import Dto

NoticeChannelName = Literal["web_push", "slack", "email"]


class NoticeChannels(Dto):
    org: str
    #: First to try first; empty tells the person nothing outside the console.
    channels: list[NoticeChannelName]
    #: True while the person has written no order of their own.
    is_default: bool


class NoticeChannelsPut(Dto):
    org: str = Field(min_length=1, max_length=120)
    channels: list[NoticeChannelName] = Field(max_length=3)

    @field_validator("channels")
    @classmethod
    def _distinct(cls, value: list[NoticeChannelName]) -> list[NoticeChannelName]:
        if len(set(value)) != len(value):
            raise ValueError("a channel may be listed once")
        return value
