# SPDX-License-Identifier: Apache-2.0
"""What the work of an app leaves behind (S112-11): the messages a phone is to send, the passes that move
customers to a version, the exports of a customer, the messages a work item received and where a mailbox was
read to. Imported through `apps.py`."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin

#: A rollout that still moves or waits: one at a time for an app of an organisation.
_LIVE = text("status IN ('planned', 'running', 'waiting')")


class AppPhoneMessage(Base, PkMixin, TimestampMixin):
    """A message an action decided a phone is to send. `effect_key` makes a replay harmless."""

    __tablename__ = "app_phone_messages"
    __table_args__ = (
        UniqueConstraint("effect_key", name="uq_app_phone_messages_effect_key"),
        CheckConstraint(
            "status IN ('queued', 'claimed', 'sent', 'failed', 'in_doubt', 'expired')", name="status"
        ),
        Index("ix_app_phone_messages_queue", "installation_id", "status"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    installation_id: Mapped[str] = mapped_column(
        ForeignKey("app_installations.id", ondelete="CASCADE"), index=True
    )
    action_id: Mapped[str] = mapped_column(ForeignKey("actions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    effect_key: Mapped[str] = mapped_column(String(200))
    #: Whose phone sends it; null when nobody is known to have decided.
    decided_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    to: Mapped[str] = mapped_column(String(32))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="queued", server_default="queued")
    device_id: Mapped[str | None] = mapped_column(
        ForeignKey("app_devices.id", ondelete="SET NULL"), nullable=True, index=True
    )
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: The system's reason, never the message.
    detail: Mapped[str | None] = mapped_column(String(200), nullable=True)


class AppRollout(Base, PkMixin, TimestampMixin):
    """One pass that moves an app's customers to a version. It is the organisation's: it names them all."""

    __tablename__ = "app_rollouts"
    __table_args__ = (
        CheckConstraint("status IN ('planned', 'running', 'waiting', 'stopped', 'done')", name="status"),
        Index(
            "uq_app_rollouts_live", "org_id", "app", unique=True, postgresql_where=_LIVE, sqlite_where=_LIVE
        ),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    #: `<plugin>/<app>`.
    app: Mapped[str] = mapped_column(String(129))
    to_version: Mapped[str] = mapped_column(String(128))
    #: The files of the target, kept while the pass runs.
    to_digest: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(16), default="planned", server_default="planned")
    #: The slugs that go before the pass waits for a person.
    first: Mapped[list[str]] = mapped_column(Json, default=list)
    started_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AppRolloutStep(Base, PkMixin, TimestampMixin):
    __tablename__ = "app_rollout_steps"
    __table_args__ = (
        UniqueConstraint("rollout_id", "installation_id", name="uq_app_rollout_steps_rollout_id"),
        CheckConstraint(
            "status IN ('planned', 'running', 'done', 'unchanged', 'failed', 'skipped')", name="status"
        ),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    rollout_id: Mapped[str] = mapped_column(ForeignKey("app_rollouts.id", ondelete="CASCADE"), index=True)
    installation_id: Mapped[str] = mapped_column(
        ForeignKey("app_installations.id", ondelete="CASCADE"), index=True
    )
    #: The order of the pass, and whether it is of the first wave.
    position: Mapped[int] = mapped_column(Integer)
    first: Mapped[bool] = mapped_column(Boolean, default=False)
    from_version: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default="planned", server_default="planned")
    changes: Mapped[list[str]] = mapped_column(Json, default=list)
    blocked_by: Mapped[list[str]] = mapped_column(Json, default=list)
    missing: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class AppExport(Base, PkMixin, TimestampMixin):
    __tablename__ = "app_exports"
    __table_args__ = (
        CheckConstraint("status IN ('preparing', 'ready', 'failed', 'expired')", name="status"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    installation_id: Mapped[str] = mapped_column(
        ForeignKey("app_installations.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(16), default="preparing", server_default="preparing")
    asked_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    #: Until when a worker holds the preparation: after it, another takes it up.
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkItemMessage(Base, PkMixin, TimestampMixin):
    """A message, a missed call, a mail or an event a work item received. `source_id`: received once."""

    __tablename__ = "work_item_messages"
    __table_args__ = (
        UniqueConstraint("project_id", "source_id", name="uq_work_item_messages_project_id"),
        CheckConstraint("via IN ('message', 'call', 'mail', 'event')", name="via"),
        Index("ix_work_item_messages_item_at", "work_item_id", "at"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"))
    via: Mapped[str] = mapped_column(String(16))
    source_id: Mapped[str] = mapped_column(String(255))
    sender: Mapped[str] = mapped_column(String(320))
    #: Empty for a missed call.
    text: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MailCursor(Base, PkMixin, TimestampMixin):
    """Where the pass of one trigger read a mailbox to."""

    __tablename__ = "mail_cursors"
    __table_args__ = (UniqueConstraint("project_id", "trigger", name="uq_mail_cursors_project_id"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    trigger: Mapped[str] = mapped_column(String(128))
    connector_id: Mapped[str] = mapped_column(ForeignKey("org_connectors.id", ondelete="CASCADE"), index=True)
    uid_validity: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    last_uid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    failing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
