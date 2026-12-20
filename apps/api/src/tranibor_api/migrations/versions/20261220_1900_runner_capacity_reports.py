# SPDX-License-Identifier: Apache-2.0
"""What the deployment's executor says its runs may hold: `runner_capacity_reports` (ADR 0340)

One row per executor kind, written by the worker that runs the executor's activities: its caps, its runs'
pod, its warm pool. Read by the platform's administrator only: on PostgreSQL the table is under forced RLS
and only the platform's scope (`*`) sees or writes it.

The downgrade drops the table; the next worker start writes it again after an upgrade.

Revision ID: 7c2e5a9d4b18
Revises: 3f6b9d2a8c14
Create Date: 2026-12-20 19:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7c2e5a9d4b18"
down_revision: str | None = "3f6b9d2a8c14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "runner_capacity_reports"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("executor", sa.String(length=64), nullable=False),
        sa.Column("report", sa.JSON(), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("executor", name=op.f(f"pk_{TABLE}")),
    )
    if _postgres():
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {TABLE}_platform_only ON {TABLE} USING ('*' = ANY(choregos_current_orgs()))")


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_platform_only ON {TABLE}")
    op.drop_table(TABLE)
