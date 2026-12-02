# SPDX-License-Identifier: Apache-2.0
"""A discussion can be pinned and searched (S63-55, ADR 0236)

`agent_sessions.pinned` (false for every existing row) and `agent_sessions.search_text` (null until the
discussion's next turn: the person's messages and the assistant's final answers, never tool output). On
PostgreSQL a GIN index serves `to_tsvector('simple', search_text)`; SQLite has no such function, its search
is a LIKE and needs no index.

Revision ID: 5a9c2e7d4b18
Revises: 3e6a8c1f5b72
Create Date: 2026-12-02 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5a9c2e7d4b18"
down_revision: str | None = "3e6a8c1f5b72"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = "ix_agent_sessions_search_text"


def upgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.add_column(sa.Column("pinned", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("search_text", sa.Text(), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            f"CREATE INDEX {INDEX} ON agent_sessions USING gin (to_tsvector('simple', coalesce(search_text, '')))"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"DROP INDEX IF EXISTS {INDEX}")
    with op.batch_alter_table("agent_sessions") as batch:
        batch.drop_column("search_text")
        batch.drop_column("pinned")
