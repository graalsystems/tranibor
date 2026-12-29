# SPDX-License-Identifier: Apache-2.0
"""What a work item waits for (ADR 0308 §1): one row per work item it is blocked by."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, PkMixin, utcnow


class WorkItemDependency(Base, PkMixin):
    """`work_item_id` waits for `blocked_by_id` (ADR 0308 §1).

    `project_id` is the waiting work item's; the other may be of another project of the same organisation
    (ADR 0390 §2). The database cannot say either with a foreign key, so the one writer
    (`services/work_item_dependencies.py`) refuses what whoever writes may not read, a work item waiting for
    itself and a cycle before it writes. The pair is unique, so a replayed link writes nothing twice
    (ADR 0008). It keys the row-level security, as `work_items` is keyed. A work item's deletion
    takes its rows on both sides."""

    __tablename__ = "work_item_dependencies"
    __table_args__ = (
        UniqueConstraint("work_item_id", "blocked_by_id", name="uq_work_item_dependencies_pair"),
        CheckConstraint("work_item_id <> blocked_by_id", name="not_itself"),
    )

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    #: The work item that waits.
    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"), index=True)
    #: The work item it waits for.
    blocked_by_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), default=utcnow, nullable=False
    )
    #: Who said so: a person's e-mail, or the door that wrote it (`tracker:internal` for its `link`).
    created_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
