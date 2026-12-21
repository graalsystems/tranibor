# SPDX-License-Identifier: Apache-2.0
"""The organisation's policy for its members' spaces (ADR 0348 §6, S105-05)."""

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
    """A member's space as an administrator sees it (ADR 0348 §7): amounts and counts, never a title or a
    content."""

    user: SpaceOwner
    state: SpaceState
    month_spent_usd: float = Field(ge=0)
    month_cap_usd: float | None = Field(ge=0)
    automations_active: int = Field(ge=0)
    last_activity_at: datetime | None


class OrgSpacePage(Dto):
    """One page of the organisation's spaces (ADR 0206)."""

    items: list[OrgSpace]
    meta: PageMeta
