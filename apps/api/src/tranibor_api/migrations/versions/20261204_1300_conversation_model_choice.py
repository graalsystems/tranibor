# SPDX-License-Identifier: Apache-2.0
"""A conversation keeps the model its person chose (S63-92, ADR 0264)

`agent_sessions.model_choice` (null for every existing row, which means the agent version's): a model the
organisation allows, chosen by the person for this conversation only; `agent_sessions.model` stays what the
turns call, resolved from it.

Revision ID: 3b8d5f1a7c62
Revises: 1c9e5a7d3b42
Create Date: 2026-12-04 13:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3b8d5f1a7c62"
down_revision: str | None = "1c9e5a7d3b42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.add_column(sa.Column("model_choice", sa.String(length=200), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.drop_column("model_choice")
