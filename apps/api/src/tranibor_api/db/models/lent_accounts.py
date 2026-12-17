# SPDX-License-Identifier: Apache-2.0
"""What a person chose for an AI account they lent to the platform's executors (ADR 0303)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class LentAccount(Base, PkMixin, TimestampMixin):
    """Where one person's lent subscription serves in one organisation, what follows a stop, and the last stop
    (ADR 0303 §2, §4). Never the token, which the secret store seals under the person's name (ADR 0297 §5).

    Under forced row-level security with an owner-only policy; deleted with its person, its organisation, and
    by the person's own withdrawal."""

    __tablename__ = "lent_accounts"
    __table_args__ = (UniqueConstraint("org_id", "user_id", "provider", name="uq_lent_accounts_one_each"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    #: `personal`, `projects` or `all` (`tranibor_core.lent_choice`).
    serves: Mapped[str] = mapped_column(String(16), default="personal")
    #: The ids of the projects named, with `serves` at `projects`.
    project_ids: Mapped[list[str]] = mapped_column(Json, default=list)
    #: `ask` or `organisation`.
    on_stop: Mapped[str] = mapped_column(String(16), default="ask")
    #: Whether their own discussions with the house assistant are answered on it too (ADR 0307).
    ask: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: The last run it stopped since it was lent or replaced: why, and when.
    stopped_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: What the person keeps of each of the plan's windows for themselves, in percent (ADR 0304 §3).
    reserve_percent: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: How full the plan was when the vendor last said so, since it was lent or replaced:
    #: `{"windows": {name: {"used", "resets_at"}}, "at"}` (`tranibor_core.subscription_usage`).
    plan_usage: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The last check its person asked for (ADR 0306): its id, which its pod speaks as, how it ended
    #: (`running` until then, `tranibor_core.account_check`) and since when. None once lent or replaced.
    check_id: Mapped[str | None] = mapped_column(String(36), nullable=True, unique=True, index=True)
    check_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
