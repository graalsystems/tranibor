# SPDX-License-Identifier: Apache-2.0
"""The last check of an AI account a person lent (S89-96, ADR 0306)

`lent_accounts.check_id`, `check_state` and `checked_at`, empty until its person asks for one. The downgrade
drops the three.

Revision ID: 3b8e5d1fa27c
Revises: 2c9e5a7f1b34
Create Date: 2026-12-16 15:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3b8e5d1fa27c"
down_revision: str | None = "2c9e5a7f1b34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "lent_accounts"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("check_id", sa.String(length=36), nullable=True))
    op.add_column(TABLE, sa.Column("check_state", sa.String(length=16), nullable=True))
    op.add_column(TABLE, sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f("ix_lent_accounts_check_id"), TABLE, ["check_id"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_lent_accounts_check_id"), table_name=TABLE)
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("checked_at")
        batch.drop_column("check_state")
        batch.drop_column("check_id")
