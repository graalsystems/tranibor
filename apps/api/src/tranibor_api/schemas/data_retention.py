# SPDX-License-Identifier: Apache-2.0
"""The data retention as a platform administrator reads it (ADR 0358): figures, never content."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class DataRetentionKind(BaseModel):
    kind: Literal[
        "run_detail",
        "events",
        "webhook_deliveries",
        "received_events",
        "network_decisions",
        "assistant_reads",
    ]
    #: The rule in days; 0 keeps for ever.
    days: int
    #: The shortest rule the deployment may set.
    min_days: int
    #: Table, indexes and large values; null where the database does not say (SQLite).
    size_bytes: int | None = None
    #: An estimate on PostgreSQL; null while the table was never analysed.
    rows: int | None = None
    oldest: datetime | None = None
    #: The last pass that applied this rule, and the rows it removed; null while none ran.
    last_pass_at: datetime | None = None
    last_deleted: int | None = None
    last_failed: bool = False


class DataCompaction(BaseModel):
    enabled: bool
    after_hours: float
    last_pass_at: datetime | None = None
    last_deleted: int | None = None
    last_failed: bool = False


class DataRetention(BaseModel):
    items: list[DataRetentionKind]
    compaction: DataCompaction
