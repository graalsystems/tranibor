# SPDX-License-Identifier: Apache-2.0
"""A person's event rules (S89-66, ADR 0271 §9 and §10): what an event addressed to them does."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AliasChoices, ConfigDict, Field, StringConstraints

from .base import Dto

EventRuleAction = Literal["notify", "propose", "task", "start"]
EventRuleSender = Literal["me", "anyone"]
#: What a bound of the contract holds: a person's rule is a cap on their own runner and subscription.
MAX_LIMIT_PER_HOUR = 60
MAX_RULES = 50
MAX_LIST = 50

Name = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class EventRuleWhere(Dto):
    """Where the event happened: a Slack or Teams channel, a Notion database. Empty matches anywhere."""

    channels: list[Name] = Field(default_factory=list, max_length=MAX_LIST)
    databases: list[Name] = Field(default_factory=list, max_length=MAX_LIST)


class EventRuleBody(Dto):
    model_config = ConfigDict(extra="forbid", from_attributes=True, populate_by_name=True)

    name: str = Field(min_length=1, max_length=120)
    #: The connectors it matches (empty: any of the organisation's).
    connectors: list[Name] = Field(default_factory=list, max_length=MAX_LIST)
    kinds: list[Literal["mention", "direct_message", "shortcut", "assigned", "comment_mention"]] = Field(
        default_factory=list, max_length=5
    )
    #: `me`: the person's own gesture; `anyone`: also what someone else wrote (then
    #: only `notify` or `propose`).
    sender: EventRuleSender = Field(
        default="me", validation_alias=AliasChoices("from", "sender"), serialization_alias="from"
    )
    where: EventRuleWhere = Field(default_factory=EventRuleWhere)
    contains: str | None = Field(default=None, min_length=1, max_length=200)
    action: EventRuleAction
    limit_per_hour: int = Field(default=10, ge=1, le=MAX_LIMIT_PER_HOUR)
    #: What the action reaches: `task` {installation, task}; `start` {workflow}; `propose` {project,
    #: workflow, fields?}; `notify` nothing.
    target: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class EventRuleCreate(EventRuleBody):
    org: str = Field(min_length=1, max_length=120)
    #: The place in the person's order; omitted, the rule goes last.
    position: int | None = Field(default=None, ge=0, le=10_000)


class EventRuleDto(EventRuleBody):
    id: str
    org: str
    position: int
    created_at: datetime


class EventRuleList(Dto):
    items: list[EventRuleDto]
