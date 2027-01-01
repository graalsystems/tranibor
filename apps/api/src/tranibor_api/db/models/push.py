# SPDX-License-Identifier: Apache-2.0
"""Web Push: a person's devices and what was sent to them (S89-45, ADR 0194)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class PushSubscription(Base, PkMixin, TimestampMixin):
    """A browser's `PushSubscription` of one person (ADR 0194 §1, §6).

    The endpoint is a capability: no route returns it after creation and no log line names more than its host.
    Under forced row-level security with an owner-only policy; ended with the session that confirmed it."""

    __tablename__ = "push_subscriptions"
    __table_args__ = (UniqueConstraint("endpoint_hash", name="uq_push_subscriptions_endpoint"),)

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    #: The session it was registered or last confirmed from: ending that session deletes the row.
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("user_sessions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    #: The installation of an app it was registered from; null for the console's.
    installation_id: Mapped[str | None] = mapped_column(
        ForeignKey("app_installations.id", ondelete="CASCADE"), nullable=True, index=True
    )
    endpoint: Mapped[str] = mapped_column(String(2048))
    #: SHA-256 of the endpoint: one endpoint belongs to one person.
    endpoint_hash: Mapped[str] = mapped_column(String(64))
    host: Mapped[str] = mapped_column(String(255))
    p256dh: Mapped[str] = mapped_column(String(128))
    auth: Mapped[str] = mapped_column(String(64))
    device_name: Mapped[str] = mapped_column(String(80))
    #: The kinds this device wants; empty means all of them.
    kinds: Mapped[list[str]] = mapped_column(Json, default=list)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_failure: Mapped[str | None] = mapped_column(String(120), nullable=True)
    #: When the last `test` message was asked for: at most one a minute.
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PushDelivery(Base, PkMixin, TimestampMixin):
    """One message to one device, unique on (subscription, kind, reference): a replica or a
    replayed pass sends
    nothing twice (ADR 0194 §3, ADR 0008)."""

    __tablename__ = "push_deliveries"
    __table_args__ = (
        UniqueConstraint("subscription_id", "kind", "reference", name="uq_push_deliveries_once"),
    )

    subscription_id: Mapped[str] = mapped_column(
        ForeignKey("push_subscriptions.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    reference: Mapped[str] = mapped_column(String(80))
    #: `queued`, `sent`, `moot`, `dropped`, `failed` (its payload could not be built).
    status: Mapped[str] = mapped_column(String(16), default="queued", server_default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
