# SPDX-License-Identifier: Apache-2.0
"""An app a member installs for themselves (ADR 0401): `projects.app_person_id`, the one person of such a
project, `projects.app_agreed`, what they agreed the app may read and do, and `work_items.app_person_id`, who started a work item from the app.

Additive, null for every row before it. An older replica ignores the columns and releases nothing by them.

Revision ID: 8f2a6c41d9b7
Revises: e7a14c9b2d35
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8f2a6c41d9b7"
down_revision: str | None = "e7a14c9b2d35"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("projects", sa.Column("app_person_id", sa.String(36), nullable=True))
    op.add_column("projects", sa.Column("app_agreed", JSON, nullable=True))
    op.add_column("work_items", sa.Column("app_person_id", sa.String(36), nullable=True))


def downgrade() -> None:
    op.drop_column("work_items", "app_person_id")
    op.drop_column("projects", "app_agreed")
    op.drop_column("projects", "app_person_id")
