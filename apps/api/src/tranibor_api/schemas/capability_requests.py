# SPDX-License-Identifier: Apache-2.0
"""What an agent asked for, and the revision that adds it (S91-24, ADR 0256 §5, §7)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from .base import Dto

AskedKind = Literal["tool", "operation", "host", "scope"]


class Prerequisite(Dto):
    """What a person must also decide for the capability to work: the agent's version cannot carry it."""

    kind: Literal["egress", "operation"]
    #: The host, or `connector:<name>.<operation>`.
    target: str
    #: `requested` (a request waits for the administrator) or `closed` (nothing was asked yet).
    state: Literal["requested", "closed"]
    #: The console page where it is decided.
    link: str


class CapabilityAsked(Dto):
    """One capability, over every run of the agent that asked for it."""

    kind: AskedKind
    name: str
    arguments: dict[str, Any] | None = None
    #: `granted` (a person or a threshold said yes at least once), `pending`, or `refused`.
    status: Literal["granted", "pending", "refused"]
    #: How many runs asked; the same capability asked again groups here instead of making one more row.
    runs: int
    #: What the latest asker said it needed it for: data a model wrote, shown escaped.
    reason: str | None = None
    #: Why it was refused, when it was (the person's reason or the rule).
    refused_reason: str | None = None
    decided_by: str | None = None
    first_asked: str
    last_asked: str
    #: The human request to answer while `status` is `pending`.
    pending_request_id: str | None = None
    #: The version proposed for it, when a person chose to add it to the agent.
    proposed_version: int | None = None
    #: Whether *Add it to the agent* applies (a granted request that no version carries yet).
    can_propose: bool = False
    #: The egress request or the operation's policy still to decide, for a host or an operation the
    #: organisation has not opened (ADR 0256 §5); empty when nothing stands in the way.
    needs: list[Prerequisite] = Field(default_factory=list)


class CapabilitiesAsked(Dto):
    items: list[CapabilityAsked] = Field(default_factory=list)


class CapabilityProposal(Dto):
    kind: AskedKind
    name: str = Field(min_length=1, max_length=300)
    #: The version the person read; the revision is made from the latest and refuses when it moved.
    base_version: int | None = Field(default=None, ge=1)
