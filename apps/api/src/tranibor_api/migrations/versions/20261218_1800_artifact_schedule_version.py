# SPDX-License-Identifier: Apache-2.0
"""A schedule runs the revision it was set on: `artifact_schedules.version` (S102-06, ADR 0334 §6)

The version of the artifact whose recipe the schedule runs, set when the owner sets the schedule and changed
only when they move it to another revision: a newer revision the house assistant writes runs on the schedule
once its owner moves the schedule to it. Null on every existing row: such a schedule runs the newest revision
a make wrote, as it did before.

Revision ID: 7d3a5c1e9b20
Revises: 8d3a5f1c7b29
Create Date: 2026-12-18 18:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7d3a5c1e9b20"
down_revision: str | None = "8d3a5f1c7b29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("artifact_schedules") as batch:
        batch.add_column(sa.Column("version", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("artifact_schedules") as batch:
        batch.drop_column("version")
