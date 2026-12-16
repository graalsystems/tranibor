# SPDX-License-Identifier: Apache-2.0
"""A work item filed with `start: false` says so (ADR 0201 §7)

`work_items.start_held`, false for every work item there is: one filed earlier without being started keeps
being started by the catch-up, as before. The downgrade drops it.

Revision ID: 2c9e5a7f1b34
Revises: 7f3d2b9c61ea
Create Date: 2026-12-16 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2c9e5a7f1b34"
down_revision: str | None = "7f3d2b9c61ea"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "work_items"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("start_held", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("start_held")
