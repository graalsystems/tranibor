# SPDX-License-Identifier: Apache-2.0
"""Data retention and run summaries (ADR 0358).

`runs` gains the three marks of the housekeeping, `retention_passes` what the last pass did, and each table
the rules empty by age an index on its time. `audit_log.target_id` widens to a run's id (128): widening a
`varchar` rewrites no row, and the chain's hashes cover the value, not the type.

Nothing is written or deleted by the upgrade.

Revision ID: 9c4e2a7b1d58
Revises: 5d1f8b3c9e27
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c4e2a7b1d58"
down_revision: str | None = "5d1f8b3c9e27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MARKS = ("finish_audited_at", "compacted_at", "detail_pruned_at")
INDEXES = (
    ("ix_runs_ended_at", "runs", "ended_at"),
    ("ix_run_events_ts", "run_events", "ts"),
    ("ix_events_ts", "events", "ts"),
    ("ix_webhook_deliveries_ts", "webhook_deliveries", "ts"),
    ("ix_received_events_received_at", "received_events", "received_at"),
    ("ix_network_decisions_last_at", "network_decisions", "last_at"),
    ("ix_assistant_reads_at", "assistant_reads", "at"),
)


def upgrade() -> None:
    for mark in MARKS:
        op.add_column("runs", sa.Column(mark, sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "retention_passes",
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.PrimaryKeyConstraint("kind", name=op.f("pk_retention_passes")),
    )
    for name, table, column in INDEXES:
        op.create_index(name, table, [column])
    with op.batch_alter_table("audit_log") as batch:
        batch.alter_column(
            "target_id", type_=sa.String(length=128), existing_type=sa.String(length=64), existing_nullable=True
        )


def downgrade() -> None:
    for name, table, _ in INDEXES:
        op.drop_index(name, table_name=table)
    op.drop_table("retention_passes")
    for mark in MARKS:
        op.drop_column("runs", mark)
    # `audit_log.target_id` stays wide: narrowing it would fail on a long run id, or cut one.
