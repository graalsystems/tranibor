# SPDX-License-Identifier: Apache-2.0
"""An organisation's usage, month by month (ADR 0383): who was active, by which door, and the closed figures.

Two tables with two lives. `usage_activity` names people, so it has a retention. `usage_months` holds counts
and sums only, so it is kept: it still answers for a month whose names, conversations and runs are gone.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json


class UsageActivity(Base):
    """One person, through one door, in one organisation, in one UTC month.

    Written in the transaction of the action it counts (`services.usage_activity`), an upsert on its key."""

    __tablename__ = "usage_activity"

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    #: The first day of the UTC month.
    month: Mapped[date] = mapped_column(Date, primary_key=True)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    #: One of `services.usage_activity.DOORS`.
    door: Mapped[str] = mapped_column(String(16), primary_key=True)
    first_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    #: Messages sent and work started, not requests.
    actions: Mapped[int] = mapped_column(Integer, default=1)


class UsageMonthRow(Base):
    """A month of an organisation that was recorded: a month without a row is unknown, never zero.

    `figures` is empty while the month is open or closing; the loop writes it once, with `closed_at`."""

    __tablename__ = "usage_months"

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    month: Mapped[date] = mapped_column(Date, primary_key=True)
    #: Since when the month's activity was recorded: its start, unless the recording began during it.
    recorded_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: `schemas.UsageFigures`, as JSON.
    figures: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
