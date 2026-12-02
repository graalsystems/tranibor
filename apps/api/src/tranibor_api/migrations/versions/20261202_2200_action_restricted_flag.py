# SPDX-License-Identifier: Apache-2.0
"""A proposal remembers that it was made after a restricted read (S63-87, ADR 0238)

`conversation_actions.tainted_restricted` (boolean, false by default): the web shows the restricted mark in
the person's language from this flag instead of parsing the English mark appended to the summary. Rows made
before it carry the mark in their summary: they are flagged from it here, once.

Revision ID: 5b8c2e6a4f19
Revises: 3d7f1a9c5e28
Create Date: 2026-12-02 22:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5b8c2e6a4f19"
down_revision: str | None = "3d7f1a9c5e28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MARK = " [drafted after reading restricted content]"


def upgrade() -> None:
    with op.batch_alter_table("conversation_actions") as batch:
        batch.add_column(
            sa.Column("tainted_restricted", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    if op.get_bind().dialect.name == "postgresql":
        # Forced RLS: the migrating role sees no row without this (S39-27, S40-22e).
        op.execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))
    op.execute(
        sa.text(
            "UPDATE conversation_actions SET tainted_restricted = :yes WHERE summary LIKE :mark"
        ).bindparams(yes=True, mark="%" + MARK)
    )


def downgrade() -> None:
    with op.batch_alter_table("conversation_actions") as batch:
        batch.drop_column("tainted_restricted")
