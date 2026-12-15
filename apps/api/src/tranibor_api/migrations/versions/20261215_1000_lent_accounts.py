# SPDX-License-Identifier: Apache-2.0
"""My AI accounts: `lent_accounts` (S89-93, ADR 0303)

Where a person's lent subscription serves in an organisation, what follows a run it stopped, and the last
stop. No token: the secret store keeps it sealed. Under forced row-level security with an owner-only policy
(the platform scope, which the workers run in, and the person). No row is written by the migration: an account
lent before it serves its person's own space, the narrowest choice. The downgrade drops the table, and with
it what each person chose.

Revision ID: c41a7e90d2b8
Revises: 5e9a3c7d1b48
Create Date: 2026-12-15 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "c41a7e90d2b8"
down_revision: str | None = "5e9a3c7d1b48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "lent_accounts"
POLICY = "'*' = ANY(choregos_current_orgs()) OR user_id = choregos_utilisateur_courant()"
_NOW = sa.text("(CURRENT_TIMESTAMP)")


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("serves", sa.String(length=16), server_default="personal", nullable=False),
        sa.Column("project_ids", Json(), nullable=False),
        sa.Column("on_stop", sa.String(length=16), server_default="ask", nullable=False),
        sa.Column("stopped_reason", sa.String(length=40), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_lent_accounts_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_lent_accounts_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lent_accounts")),
        sa.UniqueConstraint("org_id", "user_id", "provider", name="uq_lent_accounts_one_each"),
    )
    op.create_index(op.f("ix_lent_accounts_org_id"), TABLE, ["org_id"])
    op.create_index(op.f("ix_lent_accounts_user_id"), TABLE, ["user_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {TABLE}_owner_only ON {TABLE} USING ({POLICY}) WITH CHECK ({POLICY})")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_owner_only ON {TABLE}")
    op.drop_index(op.f("ix_lent_accounts_user_id"), table_name=TABLE)
    op.drop_index(op.f("ix_lent_accounts_org_id"), table_name=TABLE)
    op.drop_table(TABLE)
