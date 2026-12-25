# SPDX-License-Identifier: Apache-2.0
"""A scheduled automation within the organisation's policy: `org_connectors.scheduled_reads` and the
suspension of a schedule, `artifact_schedules.suspended_at|by|reason` (S108-01, ADR 0356 §2, §4)

`scheduled_reads` says whether members' scheduled automations may read a connector in their owner's name: true
for every connector that exists, so that what runs today still runs. The three columns of a schedule say that
an administrator suspended it, when, who and why; none is suspended by the upgrade. The downgrade drops the
four columns: a suspended schedule runs again if its owner had it on.

Revision ID: 9a4c7e2d5b18
Revises: 2d9f5b7e1a83
Create Date: 2026-12-23 16:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9a4c7e2d5b18"
down_revision: str | None = "2d9f5b7e1a83"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.add_column(sa.Column("scheduled_reads", sa.Boolean(), nullable=False, server_default=sa.true()))
    with op.batch_alter_table("artifact_schedules") as batch:
        batch.add_column(sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("suspended_by", sa.String(320), nullable=True))
        batch.add_column(sa.Column("suspended_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("artifact_schedules") as batch:
        batch.drop_column("suspended_reason")
        batch.drop_column("suspended_by")
        batch.drop_column("suspended_at")
    with op.batch_alter_table("org_connectors") as batch:
        batch.drop_column("scheduled_reads")
