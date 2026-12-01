# SPDX-License-Identifier: Apache-2.0
"""A conversation remembers the restriction of the door that opened it (S63-48, ADR 0235)

`agent_sessions.origin` (JSON, null for every existing row): `{"project_id", "writes"}` of a project-bound or
read-only MCP token that opened the discussion through `ask_assistant`. The discussion's platform tools act as
the person narrowed by it, so that asking the assistant never widens what the token could do.

Revision ID: 3e6a8c1f5b72
Revises: 7b1d3f5a9c20
Create Date: 2026-12-01 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3e6a8c1f5b72"
down_revision: str | None = "7b1d3f5a9c20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.add_column(sa.Column("origin", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.drop_column("origin")
