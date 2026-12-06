# SPDX-License-Identifier: Apache-2.0
"""What the chat door decided about a delivery (S89-64, ADR 0271 §5, §7 and §8)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func, true
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin


class ChatEventRecord(Base, PkMixin):
    """One row per addressee of a verified chat delivery, or one for a delivery that was refused, ignored or
    replayed: the outcome and nothing else. Never the payload, the text, a header, nor the vendor id of a
    person no link names (the journal of ADR 0271 §7).

    `user_id` is the member the event was addressed to, through a verified link; `NULL` for `unmatched`,
    `duplicate`, `refused` and `ignored`, and once the member is erased. `rule_id` names the rule that acted
    (S89-66; no foreign key, a deleted rule stays named). `outcome`: `routed`, `no_rule`, `unmatched`,
    `duplicate`, `refused`, `throttled` or `ignored`; `reason` is a code: set for a refusal, and `trigger`
    (or `already_open`, `reopened`) for an event a project's chat trigger took (S89-87)."""

    __tablename__ = "chat_events"
    __table_args__ = (Index("ix_chat_events_org_user_received", "org_id", "user_id", "received_at"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    #: The name of the organisation's `chat` connector that received the delivery.
    connector: Mapped[str] = mapped_column(String(64))
    #: `slack`, `teams` or `notion`.
    source: Mapped[str] = mapped_column(String(16))
    #: The vendor's event id; `NULL` for a delivery that was refused or ignored before one was read.
    event_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    kind: Mapped[str | None] = mapped_column(String(24), nullable=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    rule_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    outcome: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class EventRule(Base, PkMixin):
    """One of a person's own rules for what an event addressed to them does (S89-66, ADR 0271 §9 and §10).

    Owner-only: a restrictive policy lets only the owner (and the platform) read or write it. The first
    enabled rule that matches, in `position` order, acts; `limit_per_hour` bounds how often it may. `sender`
    is `me` (the person's own gesture) or `anyone`; `task` and `start` are written only with `me` (422), and
    at intake a third party's event is matched against `notify` and `propose` rules alone, whatever this
    table holds. `connectors`, `kinds`, `where` (`channels`, `databases`) narrow what matches; an empty
    list matches all. `target` names what the action reaches (`installation` and `task`; `workflow`;
    `project` and `workflow`), never the event's text."""

    __tablename__ = "event_rules"
    __table_args__ = (Index("ix_event_rules_org_user_position", "org_id", "user_id", "position"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    position: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    connectors: Mapped[list[str]] = mapped_column(Json, default=list)
    kinds: Mapped[list[str]] = mapped_column(Json, default=list)
    sender: Mapped[str] = mapped_column(String(8), default="me")
    where: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    contains: Mapped[str | None] = mapped_column(String(200), nullable=True)
    action: Mapped[str] = mapped_column(String(8))
    limit_per_hour: Mapped[int] = mapped_column(Integer, default=10)
    target: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EventProposal(Base, PkMixin):
    """A proposal to start a project's workflow that one of a person's `propose` rules made from a chat event
    (S89-67, ADR 0271 §11). It waits in the person's `/me/pending` and only their own session confirms it.

    Owner-only like the rules (a restrictive policy). `fields` hold what the rule's JSON pointers took from
    the event, and `permalink` the event's own link: never the vendor's payload, a header or the author. The
    title names the rule, not the event's text. `status` is `proposed`, `confirmed` or `refused`; one that is
    still `proposed` past `expires_at` (seven days on) is expired, and is nothing to confirm. `reason` is the
    refusal's. `work_item_id` is the work item a confirmation filed (no foreign key: it outlives it)."""

    __tablename__ = "event_proposals"
    __table_args__ = (
        Index("ix_event_proposals_org_user_status", "org_id", "user_id", "status"),
        UniqueConstraint("user_id", "rule_id", "connector", "event_id", name="uq_event_proposals_event"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    #: The rule that made it (no foreign key: a deleted rule stays named), and the delivery it came from.
    rule_id: Mapped[str] = mapped_column(String(36))
    connector: Mapped[str] = mapped_column(String(64))
    event_id: Mapped[str] = mapped_column(String(255))
    source: Mapped[str] = mapped_column(String(16))
    workflow: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(500))
    fields: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    permalink: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="proposed", server_default="proposed")
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    work_item_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
