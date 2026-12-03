# SPDX-License-Identifier: Apache-2.0
"""A run keeps the effort it was applied with (S91-24, ADR 0255)

`runs.effort` (null for every existing run, and for a run that asked for none): one of `auto`, `low`,
`medium`, `high` or `max`, as the model resolution applied it. A model that cannot reason applies `auto`.

Revision ID: 3d7f1a9c5e28
Revises: 9b4e6d2a8c15
Create Date: 2026-12-02 19:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3d7f1a9c5e28"
down_revision: str | None = "9b4e6d2a8c15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("effort", sa.String(length=8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("effort")
