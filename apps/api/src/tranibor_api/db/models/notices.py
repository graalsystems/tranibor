# SPDX-License-Identifier: Apache-2.0
"""A person is told in person (ADR 0246): the personal notice outbox and each person's order of channels."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin

#: A row's life: `queued` (due at `next_attempt_at`), then one of the three closed states.
QUEUED, SENT, MOOT, UNDELIVERED = "queued", "sent", "moot", "undelivered"
#: A place's only: no destination was chosen for the event (ADR 0294 §3). Born closed.
UNROUTED = "unrouted"


class PersonalNotice(Base, PkMixin, TimestampMixin):
    """One thing a person is told of: unique on (`user_id`, `kind`, `reference`), so an act retried, a route
    replayed or a second replica queues it once (ADR 0246 §1). The payload is references and a link, never
    content (§5). Under forced row-level security and a RESTRICTIVE owner-only policy, as
    `connected_accounts`: the person's own sessions and the platform scope read it, no administrator does."""

    __tablename__ = "personal_notices"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", "reference", name="uq_personal_notices_person_kind_reference"),
        Index("ix_personal_notices_due", "status", "next_attempt_at"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    reference: Mapped[str] = mapped_column(String(200))
    #: `{title, line, url}` for every channel, and `refs`, what the delivery reads to know whether the thing
    #: still waits for the person (`request_id`).
    payload: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    status: Mapped[str] = mapped_column(String(16), default=QUEUED, server_default=QUEUED)
    #: The channel being tried (index into the person's order), and the failed attempts on it.
    channel_index: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: The channel that took it, once `sent`.
    channel: Mapped[str | None] = mapped_column(String(64), nullable=True)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    #: Each attempt's outcome: `{channel, outcome, at, error?}`; an error is a class name, never a body.
    outcomes: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NoticeChannel(Base, PkMixin, TimestampMixin):
    """A person's own order of channels (ADR 0246 §4); a person with no row has the default order."""

    __tablename__ = "notice_channels"
    __table_args__ = (UniqueConstraint("org_id", "user_id", name="uq_notice_channels_member"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    #: Distinct channels (`web_push` or a connector's name, ADR 0294 §2), first to try first; empty
    #: tells the person nothing outside the console.
    channels: Mapped[list[str]] = mapped_column(Json, default=list)


class PlaceNotice(Base, PkMixin, TimestampMixin):
    """One notice for one destination of a project (ADR 0294 §8): a place several people read, where
    `PersonalNotice` is one person's. Unique on (`project_id`, `event`, `reference`, `destination`), so an
    activity replayed queues it once. Its state is the members', who read the project: isolated by the
    organisation through the project, as `work_items`. A row without a project is the organisation's own
    event (ADR 0294 §3), unique within it."""

    __tablename__ = "place_notices"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "event", "reference", "destination", name="uq_place_notices_once_per_destination"
        ),
        Index(
            "uq_place_notices_once_per_org_destination",
            "org_id",
            "event",
            "reference",
            "destination",
            unique=True,
            sqlite_where=text("project_id IS NULL"),
            postgresql_where=text("project_id IS NULL"),
        ),
        Index("ix_place_notices_due", "status", "next_attempt_at"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=True
    )
    #: What happened: `finding.recorded`, `work_item.decision_needed`. An open list (ADR 0294 §3).
    event: Mapped[str] = mapped_column(String(64))
    reference: Mapped[str] = mapped_column(String(200))
    #: The destination's name; its connector and target are read when it is delivered. Empty: `unrouted`.
    destination: Mapped[str] = mapped_column(String(64))
    #: `{title, line, url, severity}`, and `refs` (`work_item_id`, `request_id`), read again at delivery.
    payload: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    status: Mapped[str] = mapped_column(String(16), default=QUEUED, server_default=QUEUED)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    #: Each attempt's outcome: `{outcome, at, error?}`; an error is a class name, never a body.
    outcomes: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
