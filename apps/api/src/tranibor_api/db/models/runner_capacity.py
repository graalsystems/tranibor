# SPDX-License-Identifier: Apache-2.0
"""What the deployment's executor says its runs may hold (ADR 0340), one row per executor kind.

The worker that runs the executor's activities writes it at its start and every few minutes: the caps it
runs with, the pod its runs get, its warm pool. The API reads it for the platform's administrator; nothing
else reads it, and no organisation owns it (RLS: the platform's scope only).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, utcnow


class RunnerCapacityReport(Base):
    __tablename__ = "runner_capacity_reports"

    #: The executor's kind (`agent_sandbox`, `k8s_job`...): one report each, the latest.
    executor: Mapped[str] = mapped_column(String(64), primary_key=True)
    #: `tranibor_core.runner_capacity.RunnerCapacity`, as JSON.
    report: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
