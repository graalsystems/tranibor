# SPDX-License-Identifier: Apache-2.0
"""A person is told once an hour that runs wait for their offline runner (S89-55)

`outposts` gains `runs_noticed_at`, when the runner's owner was last told that runs wait for it while it was
offline. Null on every existing row: nobody was told yet. The table's row-level security is unchanged. The
downgrade drops the column, and the notice is then sent at every sweep.

Revision ID: 7d3a9c41e6b2
Revises: 5b1c8e2f7a40
Create Date: 2026-12-05 11:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7d3a9c41e6b2"
down_revision: str | None = "5b1c8e2f7a40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("outposts") as batch:
        batch.add_column(sa.Column("runs_noticed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("outposts") as batch:
        batch.drop_column("runs_noticed_at")
