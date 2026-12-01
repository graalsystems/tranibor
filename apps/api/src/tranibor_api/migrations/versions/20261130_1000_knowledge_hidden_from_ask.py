# SPDX-License-Identifier: Apache-2.0
"""A knowledge base an administrator hides from Ask (S63-71, ADR 0238): `knowledge_bases.hidden_from_ask`

Every existing base stays open to Ask under the reader's own rights (false): the flag is an opt-out.

Revision ID: 7b1d3f5a9c20
Revises: 7d2b9e4a1c6f
Create Date: 2026-11-30 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b1d3f5a9c20"
down_revision: str | None = "7d2b9e4a1c6f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.add_column(
            sa.Column("hidden_from_ask", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.drop_column("hidden_from_ask")
