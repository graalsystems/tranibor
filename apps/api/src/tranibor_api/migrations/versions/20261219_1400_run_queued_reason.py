# SPDX-License-Identifier: Apache-2.0
"""A queued run keeps why it waits: `runs.queued_reason` (finding #3299)

The executor says why a run waits for a slot ("3 of 3 runner slots taken in the namespace; 2 queued before
it"), but the platform wrote that once, in the `run.queued` event, and the console never read it. The
orchestrator now keeps the latest message on the run while it is queued; the API serves it beside "Queued".

No backfill: a run queued before this revision has no message, and one is written at its next poll. The
downgrade drops the column.

Revision ID: 3f6b9d2a8c14
Revises: 9e4b2d7c1a35
Create Date: 2026-12-19 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3f6b9d2a8c14"
down_revision: str | None = "9e4b2d7c1a35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("queued_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("queued_reason")
