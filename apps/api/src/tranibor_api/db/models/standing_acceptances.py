# SPDX-License-Identifier: Apache-2.0
"""A person accepts in advance the work items given to them (ADR 0404, S89-99)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, PkMixin, TimestampMixin

#: Whose work items an agreement accepts, from the narrowest: the person's own, those a maintainer of the
#: project opened, those any member opened. What came from outside is in none.
STANDING_OPENERS = ("mine", "maintainers", "members")
#: The ceilings the database holds too: how many days an agreement lasts, how many open items it accepts.
STANDING_DAYS = 90
STANDING_ITEMS = 50


class StandingAcceptance(Base, PkMixin, TimestampMixin):
    """The agreement a person gave, in their own session, to accept what is offered to them later: in one
    project, or in every project of the organisation they are a maintainer of (`project_id` null). No column
    says who gave it: it is `user_id`'s, and `via` is the credential of their session. Never deleted by a
    revocation: the history of who held a work item names it."""

    __tablename__ = "standing_acceptances"
    __table_args__ = (
        CheckConstraint("openers IN ('mine', 'maintainers', 'members')", name="openers"),
        CheckConstraint("via IN ('cookie', 'frame', 'surface')", name="given_in_a_session"),
        CheckConstraint(f"max_open >= 1 AND max_open <= {STANDING_ITEMS}", name="max_open"),
        CheckConstraint("expires_at > given_at", name="ends"),
        # One agreement in force per person and place: giving another ends the first.
        Index(
            "uq_standing_acceptances_in_force",
            "org_id",
            "user_id",
            text("coalesce(project_id, '')"),
            unique=True,
            sqlite_where=text("revoked_at IS NULL"),
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    openers: Mapped[str] = mapped_column(String(16))
    max_open: Mapped[int] = mapped_column(Integer)
    via: Mapped[str] = mapped_column(String(32))
    given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
