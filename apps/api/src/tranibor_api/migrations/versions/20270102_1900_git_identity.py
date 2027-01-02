# SPDX-License-Identifier: Apache-2.0
"""A person's declared Git identity (ADR TRANIBOR-3, TRANIBOR-3)

`users.git_name`, `users.git_email`, `users.git_identity_declared_at`: the identity a `Signed-off-by` line
carries when the person approves a merge. Additive and nullable: nothing is backfilled (a certificate is
personal), and an older replica ignores the columns. The downgrade drops them, and the declared identities
with them.

Revision ID: b7d3f1a96c24
Revises: 4e9b1c7d2a68
Create Date: 2027-01-02 19:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d3f1a96c24"
down_revision: str | None = "4e9b1c7d2a68"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Plain ADD COLUMN, not a batch: SQLite would rebuild `users`, and triggers on other tables refer to it.
    op.add_column("users", sa.Column("git_name", sa.String(length=200), nullable=True))
    op.add_column("users", sa.Column("git_email", sa.String(length=320), nullable=True))
    op.add_column("users", sa.Column("git_identity_declared_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "git_identity_declared_at")
    op.drop_column("users", "git_email")
    op.drop_column("users", "git_name")
