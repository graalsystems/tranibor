# SPDX-License-Identifier: Apache-2.0
"""How a project's memory ingestion last went (#2776): `memory_ingestions`."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column
from tranibor_core import utcnow

from ..base import Base, PkMixin

#: The error kept is cut to this length: enough to name the backend's answer, never a page of it.
ERROR_KEPT = 500


class MemoryIngestionRecord(Base, PkMixin):
    """One row per project: when its memory loop last pushed facts to the memory, and when it last
    failed to, with the error. The loop's activity fails after its retries and the workflow carries on,
    so without this row a memory that stopped recording left no trace outside the worker's log."""

    __tablename__ = "memory_ingestions"

    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), unique=True, index=True
    )
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The facts the last successful cycle pushed.
    last_facts: Mapped[int | None] = mapped_column(nullable=True)

    @property
    def failing(self) -> bool:
        """The last cycle failed: a failure, and no success since."""
        if self.last_failure_at is None:
            return False
        return self.last_success_at is None or self.last_failure_at > self.last_success_at

    @classmethod
    async def record(
        cls,
        session: AsyncSession,
        project_id: str,
        *,
        facts: int | None = None,
        error: BaseException | None = None,
    ) -> MemoryIngestionRecord:
        """Keep how the project's memory loop last went: a success with its facts, or a failure with its
        error, cut to `ERROR_KEPT`. Idempotent: the row is the project's, overwritten. Here rather than
        in a service because the orchestrator's `ingest_sources` writes it (ADR 0099 ratchet)."""
        row = (await session.execute(select(cls).where(cls.project_id == project_id))).scalar_one_or_none()
        if row is None:
            row = cls(project_id=project_id)
            session.add(row)
        now = utcnow()
        if error is None:
            row.last_success_at, row.last_facts = now, facts
        else:
            row.last_failure_at = now
            row.last_error = f"{type(error).__name__}: {error}"[:ERROR_KEPT]
        await session.flush()
        return row
