# SPDX-License-Identifier: Apache-2.0
"""A person's lent model subscription (ADR 0297, ADR 0303 to 0306): what the routes say. Never a value."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field
from tranibor_core.account_check import CheckState, Verdict
from tranibor_core.lent_choice import MAX_RESERVE, OnStop, Serves
from tranibor_core.project_subscriptions_switch import OrgProjectSubscriptions

from .base import Dto


class LentSubscriptionChoice(Dto):
    """Where it serves, and what follows a run it stopped (ADR 0303 §2, §4)."""

    serves: Serves
    #: Slugs, with `serves: projects` only.
    projects: list[str] = Field(default_factory=list, max_length=500)
    on_stop: OnStop = "ask"
    #: What the person keeps of each of the plan's windows for themselves (ADR 0304 §3).
    reserve_percent: int = Field(default=0, ge=0, le=MAX_RESERVE)
    #: Whether the person's own discussions with the house assistant are answered on it (ADR 0307).
    ask: bool = False


class LentSubscriptionValue(Dto):
    """What the person pastes: sealed at rest, never returned. Left out of the model's representation, so
    nothing that prints the body prints the token."""

    value: str = Field(min_length=1, max_length=4096, repr=False)
    #: Absent: what they chose before, else their own space only.
    choice: LentSubscriptionChoice | None = None


class LentSubscriptionStop(Dto):
    reason: Literal["subscription_login_required", "subscription_limit"]
    at: datetime


class LentSubscriptionCheck(Dto):
    """The last time its person asked whether it answers (ADR 0306)."""

    state: CheckState
    #: When it was asked for while it runs, then when it ended.
    at: datetime


class AccountCheckWindow(Dto):
    used: float = Field(ge=0, le=100)
    resets_at: datetime


class AccountCheckResult(Dto):
    """What a check's pod says: how the account answered, and how full its plan is when the vendor said it."""

    verdict: Verdict
    windows: dict[str, AccountCheckWindow] = Field(default_factory=dict, max_length=8)


class LentSubscriptionWindow(Dto):
    window: Literal["five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet"]
    used_percent: float
    resets_at: datetime


class LentSubscriptionUsage(Dto):
    #: When the vendor last said how full the plan is; None when it never did.
    measured_at: datetime | None = None
    windows: list[LentSubscriptionWindow]
    #: Until when no run of the person's starts on it, for what they keep for themselves.
    reserved_until: datetime | None = None
    #: The days the figures below cover: the caller's runs and discussions on it, in this organisation.
    days: int
    runs: int
    #: The answers of the caller's discussions on it (ADR 0307).
    answers: int = 0
    tokens_in: int
    tokens_out: int
    tokens_cached: int


class MyLentSubscription(Dto):
    provider: str
    #: Whether the caller lent one in this organisation.
    lent: bool
    updated_at: datetime | None = None
    #: What they chose for it; None when none is lent.
    choice: LentSubscriptionChoice | None = None
    #: The last run it stopped since it was lent or replaced.
    stopped: LentSubscriptionStop | None = None
    #: What is known of its use; None when none is lent.
    usage: LentSubscriptionUsage | None = None
    #: The last check of it; None when nobody asked since it was lent or replaced.
    check: LentSubscriptionCheck | None = None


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
