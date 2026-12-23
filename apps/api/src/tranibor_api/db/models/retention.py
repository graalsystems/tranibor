# SPDX-License-Identifier: Apache-2.0
"""What the data retention last did (ADR 0358): one row per kind, and the lease of the pass."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, false
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base


class RetentionPass(Base):
    """The platform's, of no organisation: figures of the deployment's housekeeping, no content."""

    __tablename__ = "retention_passes"

    kind: Mapped[str] = mapped_column(String(32), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    deleted: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
