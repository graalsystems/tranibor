# SPDX-License-Identifier: Apache-2.0
"""Governed actions (ADR 0035): what is proposed, what is decided, what happened."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, ConfigDict, Field

from .base import Dto, PageMeta, absent


class ActionEffectSpec(Dto):
    """An effect: its declared name (`connector.call`...), its parameters (rendered in isolated Jinja with
    `params` and `effects`), and what undoes it if a later step fails."""

    model_config = ConfigDict(extra="forbid", from_attributes=True, populate_by_name=True)

    effect: str = Field(min_length=1, max_length=128)
    with_: dict[str, Any] = Field(default_factory=dict, alias="with")
    compensate: dict[str, Any] | None = None


class Approver(Dto):
    #: The least rank an approver holds (ADR 0181 C1).
    role: Literal["contributor", "approver", "project_owner", "org_admin"] = "project_owner"
    #: An identity-provider group the approver must also belong to (ADR 0052).
    group: str | None = Field(default=None, min_length=1, max_length=200)
    min: int = Field(default=1, ge=1, le=5)


class ApprovalSpec(Dto):
    approvers: list[Approver] = Field(default_factory=lambda: [Approver()], min_length=1)
    step_up_minutes: int = Field(default=10, ge=1, le=120)
    separation_of_duties: bool = True
    #: Who may not decide, whatever their rank (ADR 0196): e-mail addresses, compared without case.
    excluded: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        default_factory=list, max_length=10
    )


class ActionCreate(Dto):
    kind: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=300)
    justification: str | None = Field(default=None, max_length=4000)
    params: dict[str, Any] = Field(default_factory=dict)
    effects: list[ActionEffectSpec] = Field(min_length=1, max_length=50)
    approval: ApprovalSpec = Field(default_factory=ApprovalSpec)
    work_item_id: str | None = None


class ActionDecisionBody(Dto):
    decision: Literal["approve", "reject"]
    reason: str | None = Field(default=None, max_length=2000)
    #: Approve WITH CHANGES (ADR 0251 §5): the call's arguments as they will run, checked as a new call of the
    #: run would be. Only with `approve`, on a run's tool call whose rule asks for two approvals or more.
    arguments: dict[str, Any] | None = None
    #: Approve now what leaves at this date (ADR 0398). Only with `approve`, and not on a run's tool call.
    send_at: AwareDatetime | None = None


class ActionSettlementBody(Dto):
    """What a person found in the system an action in doubt wrote to (S65-26, ADR 0149 §5)."""

    model_config = ConfigDict(extra="forbid")

    outcome: Literal["made", "not_made"]
    note: str = Field(min_length=1, max_length=2000)
    #: With `made` only: what the write returned, as the person read it; the effects after it cite it.
    result: dict[str, Any] | None = None


class ActionSettlementDto(Dto):
    position: int
    outcome: str
    by: str
    at: datetime
    note: str
    result: dict[str, Any] | None = None
    auth_age_seconds: int | None = None
    #: What was sent and never answered, as the effect in doubt held it.
    in_doubt: list[dict[str, Any]] = Field(default_factory=list)
    #: A personal installation's one person settled it alone (ADR 0242 §3), meeting what `rule_asked` asked
    #: of other people (`separation_of_duties`, `group:<name>`, `excluded`). Both are left out unless set, so
    #: every other settlement answers as it did before the fields existed.
    sole_member: bool | None = Field(default=None, exclude_if=absent)
    rule_asked: list[str] | None = Field(default=None, exclude_if=absent)


class ActionEffectDto(Dto):
    position: int
    key: str
    effect: str
    status: str
    attempts: int = 0
    result: dict[str, Any] | None = None
    error: str | None = None
    finished_at: datetime | None = None
    settlement: ActionSettlementDto | None = None


class ActionDto(Dto):
    id: str
    origin: str
    kind: str
    title: str
    justification: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    effects: list[dict[str, Any]] = Field(default_factory=list)
    proposed_by: dict[str, Any] = Field(default_factory=dict)
    approval: dict[str, Any] = Field(default_factory=dict)
    decisions: list[dict[str, Any]] = Field(default_factory=list)
    status: str
    result: dict[str, Any] | None = None
    error: str | None = None
    temporal_wf_id: str | None = None
    work_item_id: str | None = None
    run_id: str | None = None
    #: the project, for the organisation's decision inbox
    project_slug: str | None = None
    created_at: datetime | None = None
    finished_at: datetime | None = None
    #: The date it leaves at, chosen when it was approved (ADR 0398); None: as soon as it is approved.
    send_at: datetime | None = None
    #: Proposed by a demonstration history import (ADR 0216, point 14): deciding it plays nothing.
    imported: bool = False
    #: While it waits for a decision: the connectors it calls as whoever approves it, because their servers
    #: answer a person only (ADR 0385).
    called_as_approver: list[str] = Field(default_factory=list)
    #: What each effect sends, its templates filled in (S100-14); empty in a list.
    sends: list[dict[str, Any]] = Field(default_factory=list)
    #: the effects log, key by key
    journal: list[ActionEffectDto] = Field(default_factory=list)
    #: what a person recorded once the action was in doubt (S65-26): the same as on its effect
    settlement: ActionSettlementDto | None = None


class ActionPage(Dto):
    """One page of governed actions, newest first (ADR 0206)."""

    items: list[ActionDto]
    meta: PageMeta
