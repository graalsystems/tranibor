# SPDX-License-Identifier: Apache-2.0
"""The stored events' former type prefix leaves the rows: `choregos.run.finished` is `tranibor.run.finished`

ADR 0226 round R9c gave the internal event types their `tranibor.` name in 0.30.0. Since then the platform
writes the new type only, and until 0.31.x it read a row of `events` written before 0.30.0 under the former
`choregos.` prefix as its twin (every query on stored events matched both spellings). 0.32.0 closes that
window: this migration rewrites the rows that still carry the former prefix, so no reader has to know it.

Only `events.type` holds an internal event type: the CloudEvents `source` is not stored, `received_events`
and `webhook_deliveries` hold the trackers' and forges' own types (`scm.pr.opened`), and `run_events` holds
the runner's journal (`session/request_permission`). The audit log is not touched: it is a hash chain, and
its actions were never event types.

Idempotent: a row already rewritten no longer matches. Nothing to undo: the release before this one (0.31.x)
already reads and writes `tranibor.`.

Revision ID: adb964c7b22c
Revises: c629b27b85f6
Create Date: 2026-12-01 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "adb964c7b22c"
down_revision: str | None = "c629b27b85f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The former prefix of an internal event type, and the new one (ADR 0226, R9c).
FORMER_PREFIX = "choregos."
PREFIX = "tranibor."


def upgrade_rows(connection: Any) -> int:
    """Rewrites the rows; returns how many changed."""
    result = connection.execute(
        sa.text("UPDATE events SET type = :prefix || substr(type, :cut) WHERE type LIKE :former"),
        {"prefix": PREFIX, "cut": len(FORMER_PREFIX) + 1, "former": f"{FORMER_PREFIX}%"},
    )
    return int(result.rowcount or 0)


def upgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        # Forced RLS: the migrating role sees no row without this (S39-27, S40-22e).
        connection.execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))
    upgrade_rows(connection)


def downgrade() -> None:
    """Nothing to undo: the previous release reads and writes the new type."""
