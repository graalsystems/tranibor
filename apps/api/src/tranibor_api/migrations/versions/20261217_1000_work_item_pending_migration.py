# SPDX-License-Identifier: Apache-2.0
"""A migration sent to a paused work item is written on it until it applies (S96-06, ADR 0308 §6)

`work_items.pending_migration`, null on every row there is: no migration waits on a work item before this
revision. The interpreter of a paused work item applies a `migrate` at the resume; until then the work item
says so. The downgrade drops it.

Revision ID: 8e1a6c3d9f20
Revises: 5d2f9c40b7e1
Create Date: 2026-12-17 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "8e1a6c3d9f20"
down_revision: str | None = "5d2f9c40b7e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "work_items"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("pending_migration", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("pending_migration")
