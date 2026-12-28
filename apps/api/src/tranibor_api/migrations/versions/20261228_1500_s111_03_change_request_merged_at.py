# SPDX-License-Identifier: Apache-2.0
"""When a pull request merged and what it changed (S111-03, ADR 0390 §3): `change_requests.merged_at` and
`change_requests.changed_paths`.

Additive, both null for what merged before: a work item in progress is not told of it. An older replica leaves
them null for the merges it records.

Revision ID: 4c9e1b7d3a52
Revises: b6d3f8a1c472
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "4c9e1b7d3a52"
down_revision: str | None = "b6d3f8a1c472"
branch_labels = None
depends_on = None

TABLE = "change_requests"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("merged_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(TABLE, sa.Column("changed_paths", Json(), nullable=True))


def downgrade() -> None:
    op.drop_column(TABLE, "changed_paths")
    op.drop_column(TABLE, "merged_at")
