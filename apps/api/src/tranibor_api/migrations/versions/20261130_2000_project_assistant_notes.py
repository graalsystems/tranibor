# SPDX-License-Identifier: Apache-2.0
"""A project carries the notes its owners wrote for Ask (S63-66, ADR 0235)

`projects` gains `assistant_notes`: markdown, at most 4000 characters (the API enforces it), null on
every project that exists today.

Revision ID: 7b2d5e9a1c43
Revises: 7d2b9e4a1c6f
Create Date: 2026-11-30 20:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b2d5e9a1c43"
down_revision: str | None = "7d2b9e4a1c6f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("assistant_notes", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "assistant_notes")
