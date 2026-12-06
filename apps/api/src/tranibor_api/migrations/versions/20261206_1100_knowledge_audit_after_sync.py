# SPDX-License-Identifier: Apache-2.0
"""A knowledge base may be audited again after each sync that changed it (S88-14, ADR 0246 §9):
`knowledge_bases.audit_after_sync`, off for every existing base

Revision ID: 6f3d8a1c4b92
Revises: 2e7b4c9a6d15
Create Date: 2026-12-06 11:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6f3d8a1c4b92"
down_revision: str | None = "2e7b4c9a6d15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.add_column(sa.Column("audit_after_sync", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.drop_column("audit_after_sync")
