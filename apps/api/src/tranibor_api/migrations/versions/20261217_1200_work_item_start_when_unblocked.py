# SPDX-License-Identifier: Apache-2.0
"""A start asked while a work item is blocked is remembered (S96-03, ADR 0308 §2)

`work_items.start_when_unblocked`, a JSON column, null on every work item there is: nobody asked a blocked work
item to start before this revision. The downgrade drops it, and with it every start still waiting.

Revision ID: 85b52bfc5c80
Revises: f1aec240a62d
Create Date: 2026-12-17 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "85b52bfc5c80"
down_revision: str | None = "f1aec240a62d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "work_items"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("start_when_unblocked", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("start_when_unblocked")
