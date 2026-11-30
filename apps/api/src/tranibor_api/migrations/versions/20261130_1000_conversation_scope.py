# SPDX-License-Identifier: Apache-2.0
"""A conversation has a scope: everything, a project or a work item (S63-32, ADR 0230)

`agent_sessions.scope_kind` (`organisation` for every existing row, `project`, `work_item`) and `scope_ref`
(the project's id or the work item's id: ids, never display names), indexed with the person and the last
activity so that a screen lists "my discussions about this", newest first, without scanning.

Revision ID: 7d2b5e9a1c34
Revises: 4c8e1a7d2f90
Create Date: 2026-11-30 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7d2b5e9a1c34"
down_revision: str | None = "4c8e1a7d2f90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "agent_sessions"
INDEX = "ix_agent_sessions_user_scope"


def upgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(
            sa.Column("scope_kind", sa.String(16), nullable=False, server_default="organisation")
        )
        batch.add_column(sa.Column("scope_ref", sa.String(255), nullable=True))
    op.create_index(INDEX, TABLE, ["user_id", "scope_kind", "scope_ref", "last_activity_at"], unique=False)


def downgrade() -> None:
    op.drop_index(INDEX, table_name=TABLE)
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("scope_ref")
        batch.drop_column("scope_kind")
