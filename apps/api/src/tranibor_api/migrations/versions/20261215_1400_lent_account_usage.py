# SPDX-License-Identifier: Apache-2.0
"""What a person keeps of a lent plan, and how full it is (S89-94, ADR 0304)

`lent_accounts.reserve_percent`, 0 (nothing kept) for every account there is, and `lent_accounts.plan_usage`,
unknown until a run says it. The downgrade drops both.

Revision ID: 7f3d2b9c61ea
Revises: c41a7e90d2b8
Create Date: 2026-12-15 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "7f3d2b9c61ea"
down_revision: str | None = "c41a7e90d2b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "lent_accounts"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("reserve_percent", sa.Integer(), server_default="0", nullable=False))
    op.add_column(TABLE, sa.Column("plan_usage", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("plan_usage")
        batch.drop_column("reserve_percent")
