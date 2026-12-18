# SPDX-License-Identifier: Apache-2.0
"""A revision records what it showed when it was opened before delivery: `artifacts.checks` (S97-04, ADR 0309 §6)

The render check's document (`render-check.schema.json`), written once by the check's pod or by the platform
when the pod said nothing, outside the revision's digest. Null on every existing row, on a work item's
revision and on a diagram's: nothing checked them.

Revision ID: 8c41e7a2d5f0
Revises: 3c7b1e9a5d40
Create Date: 2026-12-17 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "8c41e7a2d5f0"
down_revision: str | None = "3c7b1e9a5d40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("artifacts") as batch:
        batch.add_column(sa.Column("checks", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("artifacts") as batch:
        batch.drop_column("checks")
