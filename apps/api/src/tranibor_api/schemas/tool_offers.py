# SPDX-License-Identifier: Apache-2.0
"""A tool is offered to groups, approved by an administrator and taken by members (ADR 0338 §1, S102-11): the
DTOs of `openapi.yaml`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .base import Dto

ToolOfferState = Literal["pending", "approved", "refused", "withdrawn", "revoked"]
#: The most groups one offer names.
MAX_OFFER_GROUPS = 20


class ToolOfferCreate(Dto):
    """What the owner offers: one revision of their automation (`version`, the newest a make wrote when
    absent), the groups whose members may take it, what it does, and the values a member starts from
    (`params`, the revision's own when absent)."""

    version: int | None = Field(default=None, ge=1)
    groups: list[str] = Field(min_length=1, max_length=MAX_OFFER_GROUPS)
    description: str = Field(min_length=1, max_length=2000)
    params: dict[str, Any] | None = None


class ToolOfferDecision(Dto):
    """An administrator's approval names the digest of the script they read; a refusal or a revocation says
    why."""

    script_digest: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    reason: str | None = Field(default=None, max_length=500)


class ToolOfferTool(Dto):
    connector: str
    operations: list[str]


class ToolOfferTaker(Dto):
    """Who took the offer and on which of its revisions: never their outputs, runs or values."""

    member: str
    version: int
    taken_at: datetime


class ToolOffer(Dto):
    """One offer: the revision it names (its script, tools and form), its groups, its state and, for its
    owner, who took it."""

    id: str
    artifact_id: str
    title: str
    description: str
    owner: str
    version: int
    script_digest: str
    script: str
    question: str
    tools: list[ToolOfferTool]
    parameters: dict[str, Any] | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    groups: list[str]
    state: ToolOfferState
    created_at: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None
    reason: str | None = None
    withdrawn_at: datetime | None = None
    #: The members who took it and follow it, for its owner only (empty for anyone else).
    takers: list[ToolOfferTaker] = Field(default_factory=list)
    #: For a member: the copy they took of this tool, whichever of its offers it follows; null otherwise.
    taken_artifact_id: str | None = None


class ToolOfferList(Dto):
    items: list[ToolOffer]
    #: Whether the caller may approve, refuse and revoke (an organisation administrator).
    can_decide: bool = False


class TakenFrom(Dto):
    """Where a member's copy comes from: the offer it follows, a newer approved one they may move to, and
    whether its approval was revoked (its runs are refused, its schedule stopped)."""

    offer: ToolOffer
    newer: ToolOffer | None = None
    revoked: bool = False


class ArtifactOffers(Dto):
    """The offers of an automation, as its page shows them: those its owner made of it, or, for a copy a
    member took, where it comes from (it is never offered again)."""

    artifact_id: str
    items: list[ToolOffer]
    taken: TakenFrom | None = None


class ToolTaken(Dto):
    """The member's own automation a take made: an artifact of their personal space."""

    artifact_id: str
    offer_id: str
    version: int


class ToolFollow(Dto):
    offer_id: str = Field(min_length=1, max_length=36)


class ToolFollowed(Dto):
    """The copy moved to a newer approved revision: its next version, and whether the member's values still
    fit its form (`params_problem` says what to fix otherwise; the offer's values are used until then)."""

    artifact_id: str
    offer_id: str
    version: int
    params_kept: bool
    params_problem: str | None = None
