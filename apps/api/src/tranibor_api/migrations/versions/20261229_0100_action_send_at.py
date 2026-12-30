# SPDX-License-Identifier: Apache-2.0
"""An approved action may leave at a date its approver chose (ADR 0398): `actions.send_at`.

Additive, null for every action before it. An older replica ignores the column and its relay would start a
dated action at once: during a rolling upgrade, a date given is honoured once every replica runs this version.

Revision ID: c5e7a1d94f36
Revises: 4c9e1b7d3a52
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c5e7a1d94f36"
down_revision: str | None = "4c9e1b7d3a52"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("actions", sa.Column("send_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("actions", "send_at")
