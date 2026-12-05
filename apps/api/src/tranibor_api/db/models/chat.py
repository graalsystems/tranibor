# SPDX-License-Identifier: Apache-2.0
"""What the chat door decided about a delivery (S89-64, ADR 0267 §5, §7 and §8)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, PkMixin


class ChatEventRecord(Base, PkMixin):
    """One row per addressee of a verified chat delivery, or one for a delivery that was refused, ignored or
    replayed: the outcome and nothing else. Never the payload, the text, a header, nor the vendor id of a
    person no link names (the journal of ADR 0267 §7).

    `user_id` is the member the event was addressed to, through a verified link; `NULL` for `unmatched`,
    `duplicate`, `refused` and `ignored`, and once the member is erased. `rule_id` names the rule that acted
    (S89-66; no foreign key, a deleted rule stays named). `outcome`: `routed`, `no_rule`, `unmatched`,
    `duplicate`, `refused`, `throttled` or `ignored`; `reason` is a code, set for a refusal only."""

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
