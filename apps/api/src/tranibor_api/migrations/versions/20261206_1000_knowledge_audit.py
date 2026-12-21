# SPDX-License-Identifier: Apache-2.0
"""A knowledge base's last audit (S88-09, ADR 0246 §9): `knowledge_bases.audit`

Revision ID: 2e7b4c9a6d15
Revises: 9d4a6e2b1f70
Create Date: 2026-12-06 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "2e7b4c9a6d15"
down_revision: str | None = "9d4a6e2b1f70"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.add_column(sa.Column("audit", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.drop_column("audit")
