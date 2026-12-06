# SPDX-License-Identifier: Apache-2.0
"""A turn counts its own tool calls where it started (S89-36, ADR 0262 §11)

`agent_sessions` gains `turn_tool_calls_base`: the conversation's `tool_calls` when its current turn was taken.
A turn that reaches its tools over `/internal/agent-sessions/{id}/tools` is a series of requests with no
process to keep a count, so the per-turn cap reads the turn's calls as the running total past that base.
Zero on every existing row: a turn taken before this revision counts the whole conversation, which only
tightens its cap, and the next turn sets it.

The table's row-level security is unchanged. The downgrade drops the column.

Revision ID: 7c3e9a15d2b8
Revises: 5d1b8e3a7c24
Create Date: 2026-12-06 01:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7c3e9a15d2b8"
down_revision: str | None = "5d1b8e3a7c24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.add_column(sa.Column("turn_tool_calls_base", sa.Integer(), server_default="0", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.drop_column("turn_tool_calls_base")
