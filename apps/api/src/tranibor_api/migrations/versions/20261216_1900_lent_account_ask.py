# SPDX-License-Identifier: Apache-2.0
"""Whether a lent AI account answers its person's discussions too (S89-97, ADR 0307)

`lent_accounts.ask`, false on every row there is: nobody's discussion moves to their account until they say so.

Revision ID: 5d2f9c40b7e1
Revises: 3b8e5d1fa27c
Create Date: 2026-12-16 19:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5d2f9c40b7e1"
down_revision: str | None = "3b8e5d1fa27c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "lent_accounts"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("ask", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("ask")
