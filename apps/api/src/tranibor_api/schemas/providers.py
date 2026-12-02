# SPDX-License-Identifier: Apache-2.0
"""Model providers (ADR 0258): what the console declares, and what it never gives back."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .base import Dto, PageMeta

ProviderKind = Literal["litellm", "openai-compatible", "openrouter", "direct"]
ProviderLevel = Literal["platform", "organisation"]
ProviderStatus = Literal["untested", "ok", "error", "no_key", "disabled"]
Capability = Literal["list_models", "virtual_keys", "hard_budget", "spend_readback", "teams", "pricing"]
NAME_PATTERN = r"^[a-z][a-z0-9-]{1,39}$"


class ModelProviderKey(Dto):
    """That a key is set and when: never the key, never a hash or a fingerprint of it."""

    set: bool
    set_at: datetime | None = None
    set_by: str | None = None


class ModelProvider(Dto):
    name: str = Field(pattern=NAME_PATTERN)
    display_name: str | None = Field(default=None, max_length=80)
    kind: ProviderKind
    level: ProviderLevel
    base_url: str | None = None
    enabled: bool
    status: ProviderStatus
    key: ModelProviderKey
    capabilities: list[Capability]
    egress_host: str | None = None
    last_error: str | None = None
    last_tested_at: datetime | None = None
    model_count: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ModelProviderCreate(Dto):
    name: str = Field(pattern=NAME_PATTERN)
    kind: ProviderKind
    display_name: str | None = Field(default=None, max_length=80)
    base_url: str | None = Field(default=None, max_length=2048)
    enabled: bool = True


class ModelProviderUpdate(Dto):
    display_name: str | None = Field(default=None, max_length=80)
    base_url: str | None = Field(default=None, max_length=2048)
    enabled: bool | None = None


class ModelProviderPage(Dto):
    items: list[ModelProvider]
    meta: PageMeta


class ModelProviderTest(Dto):
    ok: bool
    capabilities: list[str]
    model_count: int | None = None
    latency_ms: int | None = None
    error: str | None = None
