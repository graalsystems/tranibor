# SPDX-License-Identifier: Apache-2.0
"""What `@` offers in the box of a discussion (S109-06, ADR 0362 §8 and §9)."""

from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict, Field

from .agent_sessions import MentionKind
from .base import Dto


class MentionQuery(Dto):
    """What `@` looks for, in the body: what is typed never goes in an address (ADR 0266)."""

    model_config = ConfigDict(extra="forbid")

    q: str = Field(default="", max_length=200)
    kind: MentionKind | None = None
    #: `<kind>:<ref>` of a choice whose `opens` is true.
    within: str | None = Field(default=None, max_length=300)
    project: str | None = Field(default=None, max_length=200)
    #: The most choices of each kind.
    limit: int = Field(default=5, ge=1, le=50)


class MentionChoice(Dto):
    kind: MentionKind
    ref: str
    title: str
    detail: str | None = None
    codes: list[str] = Field(default_factory=list)
    project: str | None = None
    layout: Literal["document", "slides", "sheet", "page", "diagram"] | None = None
    opens: bool = False


class MentionGroup(Dto):
    kind: MentionKind
    items: list[MentionChoice]
    more: bool = False


class MentionChoices(Dto):
    q: str
    groups: list[MentionGroup] = Field(default_factory=list)
    kinds: list[MentionKind] = Field(default_factory=list)
