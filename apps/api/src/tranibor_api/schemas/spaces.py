# SPDX-License-Identifier: Apache-2.0
"""A member's space: the organisation's policy for its members' spaces and its administrator's view (ADR 0348
§6 and §7, S105-05, S105-06), and the space as its owner sees it with what runs in their name (§1 and §8,
S105-07). The shapes of `openapi.yaml`'s tag `spaces` (S105-01), field for field.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from .base import Dto, PageMeta

Host = Annotated[str, StringConstraints(min_length=1, max_length=253)]
AudienceGroup = Annotated[str, StringConstraints(min_length=1, max_length=255)]
#: The reserved audience: every member of the organisation (ADR 0236).
MEMBERS = "@members"
#: The monthly cap per person an organisation that never set its policy reads, in USD.
DEFAULT_MONTH_CAP_USD = 50.0
#: The hosts a space's runs reach under a policy nobody set: the default project policy's own (the `solo`
#: preset's `sandbox.network.allow_domains`), so a space reaches what any new project reaches.
DEFAULT_SPACE_HOSTS: tuple[str, ...] = (
    "github.com",
    "pypi.org",
    "files.pythonhosted.org",
    "githubusercontent.com",
    "registry.npmjs.org",
)


class SpaceNetwork(Dto):
    """What a space's runs may reach, in the words of a project policy's `sandbox.network` (ADR 0070)."""

    allow_domains: list[Host] = Field(default_factory=list)
    deny_domains: list[Host] = Field(default_factory=list)


class SpacePolicy(Dto):
    """The organisation's policy for its members' spaces: every field has a default, which an organisation
    that never set it reads; a PUT replaces it whole."""

    audience_groups: list[AudienceGroup] = Field(default_factory=lambda: [MEMBERS])
    month_cap_usd: float | None = Field(default=DEFAULT_MONTH_CAP_USD, ge=0)
    run_cap_usd: float | None = Field(default=None, gt=0)
    network: SpaceNetwork = Field(
        default_factory=lambda: SpaceNetwork(allow_domains=list(DEFAULT_SPACE_HOSTS))
    )
    memory_enabled: bool = True
    personal_runner_allowed: bool = True
    lent_subscription_allowed: bool = True
    #: Whether a space's web search may go through an engine that reuses queries, or does not say whether it
    #: does (ADR 0386). Off unless the administrator says so; never wider than the organisation's ceiling.
    search_query_reuse_allowed: bool = False
    run_retention_days: int = Field(default=90, ge=1, le=3650)
    discussion_retention_days: int | None = Field(default=None, ge=1, le=3650)
    frozen_retention_days: int = Field(default=30, ge=0, le=3650)


#: A space's state (ADR 0348 §10): `frozen` once its member left the organisation.
SpaceState = Literal["active", "frozen"]


class SpaceOwner(Dto):
    id: str
    display_name: str
    email: str


class OrgSpace(Dto):
    """A member's space as an administrator sees it (ADR 0348 §7): counts, never a title or a content. What
    it spent is its person's alone: null on anyone else's row (ADR 0344 §9)."""

    user: SpaceOwner
    state: SpaceState
    month_spent_usd: float | None = Field(ge=0)
    month_cap_usd: float | None = Field(ge=0)
    automations_active: int = Field(ge=0)
    last_activity_at: datetime | None


class OrgSpacePage(Dto):
    """One page of the organisation's spaces (ADR 0206)."""

    items: list[OrgSpace]
    meta: PageMeta


#: `<kind>:<row id>`, unambiguous across kinds (the contract's `SpaceAutomationId`).
AUTOMATION_ID = r"^(recipe|task|event_rule):[A-Za-z0-9._-]{1,128}$"

SpaceAutomationKind = Literal["recipe", "task", "event_rule"]
SpaceAutomationState = Literal["active", "paused", "failing", "stopped"]
RunOutcome = Literal["running", "succeeded", "failed", "stopped"]


class SpaceAutomationLastRun(Dto):
    at: datetime
    outcome: RunOutcome
    work_item_id: str | None = None


class SpaceAutomation(Dto):
    id: str = Field(pattern=AUTOMATION_ID)
    kind: SpaceAutomationKind
    title: str
    trigger: str
    last_run: SpaceAutomationLastRun | None = None
    next_run_at: datetime | None = None
    month_spent_usd: float = Field(default=0.0, ge=0)
    state: SpaceAutomationState
    state_detail: str | None = None
    open_path: str


class SpaceAutomationPage(Dto):
    items: list[SpaceAutomation] = Field(default_factory=list)
    meta: PageMeta = Field(default_factory=PageMeta)


class SpaceMonth(Dto):
    period: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    spent_usd: float = Field(ge=0)
    cap_usd: float | None = Field(default=None, ge=0)


class MySpaceCounts(Dto):
    discussions: int = Field(ge=0)
    automations_active: int = Field(ge=0)
    runs_open: int = Field(ge=0)
    waiting: int = Field(ge=0)


class MySpacePolicy(Dto):
    may_spend: bool
    month_cap_usd: float | None = Field(default=None, ge=0)
    run_cap_usd: float | None = Field(default=None, ge=0)
    network: SpaceNetwork = Field(default_factory=SpaceNetwork)
    memory_enabled: bool
    personal_runner_allowed: bool
    lent_subscription_allowed: bool
    #: Whether a web search made from the space may go to an engine that may reuse it: the organisation's
    #: space policy accepts it and its ceiling does too (ADR 0386). What the person is told, never the
    #: setting itself.
    search_may_reuse_queries: bool
    run_retention_days: int = Field(ge=1)
    discussion_retention_days: int | None = Field(default=None, ge=1)


class MySpace(Dto):
    id: str
    org: str
    created_at: datetime
    state: SpaceState
    month: SpaceMonth
    counts: MySpaceCounts
    policy: MySpacePolicy
