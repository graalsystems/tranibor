# SPDX-License-Identifier: Apache-2.0
"""A `files` knowledge base may be indexed without being served by its index (S88-07, ADR 0246 §3):
`knowledge_bases.indexed`

Every existing base keeps its behaviour (false): an `index` base is indexed by its mode, a `files` base is not.

Revision ID: 3a8e0c5d7b21
Revises: c629b27b85f6
Create Date: 2026-12-01 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3a8e0c5d7b21"
down_revision: str | None = "c629b27b85f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.add_column(sa.Column("indexed", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.drop_column("indexed")
