# SPDX-License-Identifier: Apache-2.0
"""Standing delegations (ADR 0137 points 3-4, S63-14): the DTOs of `/me/delegations`; and an automation's
(S102-12, ADR 0338 §2): `/artifacts/{id}/delegation`."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .base import Dto


class DelegationCreate(Dto):
    """What a person agrees to: the task, and the exact needs it reads (`agree_to` must equal the list the
    409 shows). `expires_in_days` defaults to 90 and is capped by the installation's maximum."""

    org: str = Field(min_length=1, max_length=64)
    assistant: str = Field(min_length=1, max_length=63)
    task: str = Field(min_length=1, max_length=63)
    agree_to: list[str] = Field(default_factory=list, max_length=64)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class DelegationNeed(Dto):
    need: str
    operations: list[str]
    #: `member_secret`: an automation's read of a server that requires the member's own token (ADR 0334 §10).
    identity: Literal["service", "user_exchange", "user_consent", "member_secret"]


class Delegation(Dto):
    id: str
    org: str
    assistant: str
    task: str
    needs: list[DelegationNeed]
    granted_at: datetime
    expires_at: datetime
    revoked_at: datetime | None = None
    #: `active`, `suspended` (with `suspended_reason`), `revoked`, or `expired` (the clock, never stored).
    status: Literal["active", "suspended", "revoked", "expired"]
    suspended_reason: str | None = None
    manifest_digest: str
    #: When the person was told it ends soon (the reminder, once), if they were.
    reminded_at: datetime | None = None
    #: The automation it covers (S102-12): the artifact, and the script's digest of the revision. `task` is
    #: then `make`, and `needs` are the recipe's reads made in a person's mode, by connector.
    artifact: str | None = None
    script_digest: str | None = None


class DelegationList(Dto):
    items: list[Delegation]


# -- an automation's (S102-12, ADR 0338 §2) ----------------------------------------------------------------


class AutomationDelegationCreate(Dto):
    """What a person agrees to for an automation: the reads of one revision of its recipe made in their name
    (`agree_to`, `connector__operation`, must equal the list `GET` shows), for `version` (the revision the
    schedule runs when omitted, else the newest). `expires_in_days` defaults to 90, capped by the assistant's
    maximum."""

    version: int | None = Field(default=None, ge=1)
    agree_to: list[str] = Field(default_factory=list, max_length=64)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class AutomationRead(Dto):
    """The reads of one connector a revision makes, and as whom a scheduled run makes them: in the person's
    name (`person`, under their delegation) or in the connector's own identity (`connector`)."""

    connector: str
    operations: list[str]
    identity: Literal["person", "connector"]
    #: The person's mode (`user_exchange`, `user_consent`, `member_secret`) when `identity` is `person`.
    mode: str | None = None


class ScheduleRefusedRead(Dto):
    """A read a scheduled run cannot make, that a run by hand can (S108-02, ADR 0356 §1, §2)."""

    connector: str
    operation: str
    code: Literal["forbidden_by_policy", "connector_off_schedule"]
    sentence: str


class AutomationDelegation(Dto):
    """The state of an automation's delegation, for the revision `version` (ADR 0338 §4): `not_needed` (it
    reads nothing in the person's name), `none`, `active` until `expires_at`, `expired`, or `suspended` with
    `reason` (the reads changed, another revision, the person left the assistant's audience)."""

    artifact_id: str
    version: int
    script_digest: str
    state: Literal["not_needed", "none", "active", "expired", "suspended"]
    expires_at: datetime | None = None
    reason: str | None = None
    #: What `expires_at` comes from (ADR 0356 §8): the days agreed to, or how long the identity provider lets
    #: the offline session live when that is sooner. Null without an agreement.
    bounded_by: Literal["agreement", "identity_provider"] | None = None
    #: What `POST` takes in `agree_to` to agree to this revision's reads in the person's name.
    agree_to: list[str] = Field(default_factory=list)
    reads: list[AutomationRead] = Field(default_factory=list)
    #: The reads of this revision a scheduled run cannot make (S108-02): while there is one, it is neither
    #: agreed to nor scheduled.
    refused_reads: list[ScheduleRefusedRead] = Field(default_factory=list)
    #: The delegation the state is read from, when there is one.
    delegation: Delegation | None = None
