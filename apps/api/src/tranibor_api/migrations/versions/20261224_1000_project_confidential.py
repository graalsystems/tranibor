# SPDX-License-Identifier: Apache-2.0
"""A project kept to its own members: `projects.confidential` (ADR 0372)

Every existing project stays open to the organisation's roles. The downgrade drops the column, so the
projects that were confidential are read by the organisation's roles again.

Revision ID: 3c7a9e51d2b8
Revises: 9a4c7e2d5b18
Create Date: 2026-12-24 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3c7a9e51d2b8"
down_revision: str | None = "9a4c7e2d5b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("confidential", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("confidential")
