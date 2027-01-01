# SPDX-License-Identifier: Apache-2.0
"""A work item marked as not to be explained in public (TRANIBOR-21, ADR 0402): `work_items.withhold_in_public`.

Expand only: a boolean with a server default of false, so every existing row and any replica that predates the
column stay valid, and no backfill is needed. An older replica ignores the column. The downgrade drops it.

Revision ID: 3e7b1d9f4a62
Revises: 8f2a6c41d9b7
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "3e7b1d9f4a62"
down_revision: str | None = "8f2a6c41d9b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "work_items",
        sa.Column("withhold_in_public", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("work_items", "withhold_in_public")
