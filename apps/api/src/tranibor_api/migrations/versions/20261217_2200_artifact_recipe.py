# SPDX-License-Identifier: Apache-2.0
"""A revision a make wrote keeps the recipe that made it: `artifacts.recipe` (S97-08, ADR 0309 §5)

The script, the request, the inputs by name and digest and the job image (`tranibor_core.make.Recipe`), written
once when the make is delivered, outside the revision's digest. Null on every existing row: no make wrote them.

Revision ID: 3e9b72c1a6d4
Revises: 8c41e7a2d5f0
Create Date: 2026-12-17 18:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "3e9b72c1a6d4"
down_revision: str | None = "8c41e7a2d5f0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("artifacts") as batch:
        batch.add_column(sa.Column("recipe", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("artifacts") as batch:
        batch.drop_column("recipe")
