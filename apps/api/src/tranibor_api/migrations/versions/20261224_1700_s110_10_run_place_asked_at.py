# SPDX-License-Identifier: Apache-2.0
"""A run that waits for its organisation's limit says when it last asked: `runs.place_asked_at` (ADR 0379)

A run beyond its organisation's limit of agents at work waits before anything of it is prepared. Its row must
say so apart from `queued`, which a run waiting for an executor's slot has too, and must say when the run last
asked, so that one whose interpreter died does not hold the line.

No backfill: a run queued before this revision waits for no organisation's limit. The downgrade drops the
column; a run still waiting then is prepared by its interpreter's next attempt as a new one is.

Revision ID: 6e1a9c3f7d52
Revises: 3b7e5d90c1f4
Create Date: 2026-12-24 17:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6e1a9c3f7d52"
down_revision: str | None = "3b7e5d90c1f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("place_asked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # Not `batch_alter_table`: on SQLite it copies the table and loses its expression index (`ix_runs_ended`).
    op.drop_column("runs", "place_asked_at")
