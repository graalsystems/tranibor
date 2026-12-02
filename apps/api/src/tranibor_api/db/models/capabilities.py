# SPDX-License-Identifier: Apache-2.0
"""What an agent was granted for one run (ADR 0256): `run_capability_grants`."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, utcnow


class RunCapabilityGrant(Base, PkMixin):
    """One capability a person granted to one run: a tool, an operation, an egress host or a path.

    The grant ends with the run (it is read for that run only) and widens nothing the ceiling or a `deny`
    forbids: the readers intersect it again at every call. `request_id` is the human request that
    decided it; `arguments` narrows an `operation` grant (ADR 0128)."""

    __tablename__ = "run_capability_grants"
    __table_args__ = (
        UniqueConstraint("run_id", "kind", "name", name="uq_run_capability_grants_run_capability"),
    )

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(300))
    arguments: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    granted_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
