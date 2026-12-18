# SPDX-License-Identifier: Apache-2.0
"""What is left of a project erased for good (ADR 0313)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, PkMixin


class ErasedProject(Base, PkMixin):
    """What is left of a project erased for good (ADR 0313): its slug, kept so that no new project takes it.

    The memory service, Temporal's closed workflows and what provisioning created outside the database are
    named by the slug and outlive the erasure: a new project under the same slug would read the old memory and
    collide with the old workflow ids. The row names who erased it and when; the old id is a plain string, the
    project's row being gone.
    """

    __tablename__ = "erased_projects"
    __table_args__ = (UniqueConstraint("org_id", "slug", name="uq_erased_projects_org_slug"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    slug: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    project_id: Mapped[str] = mapped_column(String(36))
    erased_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    erased_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
