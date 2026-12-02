# SPDX-License-Identifier: Apache-2.0
"""A conversation keeps its reasoning effort (S91-15, ADR 0255)

`agent_sessions.effort` (null for every existing row, which means the agent version's): one of `auto`, `low`,
`medium`, `high` or `max`, set by the person for this conversation only and read by every turn after.

Revision ID: 8a4f2c6d1e97
Revises: 9e2b4d6f8a13
Create Date: 2026-12-02 16:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8a4f2c6d1e97"
down_revision: str | None = "9e2b4d6f8a13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.add_column(sa.Column("effort", sa.String(length=8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.drop_column("effort")
