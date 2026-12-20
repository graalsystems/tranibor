# SPDX-License-Identifier: Apache-2.0
"""A plugin approval keeps its reasons structured: `org_plugin_approvals.reasons` (S102-20)

A request waiting for a second administrator kept why as one English sentence (`reason`), which the
console showed inside a sentence of its own language. The request now keeps the same reasons as
`{kind, name, detail}` too, and the console says them in the reader's language; `reason` stays, the CLI and
API tokens read it.

No backfill: a request recorded before this revision has no `reasons`, and the console shows its `reason`.
The downgrade drops the column.

Revision ID: 5c2e8a7d4b91
Revises: 4b8e2c6a9d13
Create Date: 2026-12-20 21:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5c2e8a7d4b91"
down_revision: str | None = "4b8e2c6a9d13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("org_plugin_approvals") as batch:
        batch.add_column(sa.Column("reasons", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("org_plugin_approvals") as batch:
        batch.drop_column("reasons")
