# SPDX-License-Identifier: Apache-2.0
"""How a project's runs last read its memory (#3544): `memory_ingestions.read_*`

A stage that cannot read its memory goes on with an empty context pack. On an operator's production instance
every read timed out for a month and the memory's health said "ok": it was derived from the ingestion loop
alone. Three nullable columns keep the last read that answered, the last that failed and why. No data to move;
the downgrade drops them.

Revision ID: 8c2e5a7f1d34
Revises: 3e9b7a1d5c42
Create Date: 2026-12-21 16:30:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8c2e5a7f1d34"
down_revision: str | None = "3e9b7a1d5c42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "memory_ingestions"


def upgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(sa.Column("read_success_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("read_failure_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("read_error", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("read_error")
        batch.drop_column("read_failure_at")
        batch.drop_column("read_success_at")
