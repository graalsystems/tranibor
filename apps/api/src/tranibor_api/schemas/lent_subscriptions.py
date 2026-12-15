# SPDX-License-Identifier: Apache-2.0
"""A person's lent model subscription (ADR 0297, ADR 0303): what the routes say. Never a value."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field
from tranibor_core.lent_choice import OnStop, Serves
from tranibor_core.project_subscriptions_switch import OrgProjectSubscriptions

from .base import Dto


class LentSubscriptionChoice(Dto):
    """Where it serves, and what follows a run it stopped (ADR 0303 §2, §4)."""

    serves: Serves
    #: Slugs, with `serves: projects` only.
    projects: list[str] = Field(default_factory=list, max_length=500)
    on_stop: OnStop = "ask"


class LentSubscriptionValue(Dto):
    """What the person pastes: sealed at rest, never returned. Left out of the model's representation, so
    nothing that prints the body prints the token."""

    value: str = Field(min_length=1, max_length=4096, repr=False)
    #: Absent: what they chose before, else their own space only.
    choice: LentSubscriptionChoice | None = None


class LentSubscriptionStop(Dto):
    reason: Literal["subscription_login_required", "subscription_limit"]
    at: datetime


class MyLentSubscription(Dto):
    provider: str
    #: Whether the caller lent one in this organisation.
    lent: bool
    updated_at: datetime | None = None
    #: What they chose for it; None when none is lent.
    choice: LentSubscriptionChoice | None = None
    #: The last run it stopped since it was lent or replaced.
    stopped: LentSubscriptionStop | None = None


class LentSubscriptionProject(Dto):
    slug: str
    name: str
    #: Why a lent subscription serves no run there now.
    refused: Literal["masked", "masking_required"] | None = None


class MyLentSubscriptionList(Dto):
    #: Whether a subscription can be lent here now; false: what is listed can only be withdrawn.
    open: bool
    items: list[MyLentSubscription]
    #: The organisation's `project_subscriptions`; None: a lent subscription serves personal spaces only.
    in_projects: OrgProjectSubscriptions | None = None
    #: The projects the caller may choose; none while `in_projects` is None.
    projects: list[LentSubscriptionProject] = Field(default_factory=list)
