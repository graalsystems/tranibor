# SPDX-License-Identifier: Apache-2.0
"""A person's own event rules: `event_rules` (S89-66, ADR 0273 §9 and §10)

Organisation RLS, and a RESTRICTIVE owner-only policy (as `connected_accounts`): only the owner, and the
platform, read or write a rule.

Revision ID: 9e4a2c6b8d10
Revises: 7c3d9e1a5b64
Create Date: 2026-12-06 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "9e4a2c6b8d10"
down_revision: str | None = "7c3d9e1a5b64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "event_rules"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("connectors", Json(), nullable=False),
        sa.Column("kinds", Json(), nullable=False),
        sa.Column("sender", sa.String(length=8), nullable=False),
        sa.Column("where", Json(), nullable=False),
        sa.Column("contains", sa.String(length=200), nullable=True),
        sa.Column("action", sa.String(length=8), nullable=False),
        sa.Column("limit_per_hour", sa.Integer(), nullable=False),
        sa.Column("target", Json(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_event_rules_org_id_organizations"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_event_rules_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event_rules")),
    )
    op.create_index(op.f("ix_event_rules_org_id"), TABLE, ["org_id"], unique=False)
    op.create_index(op.f("ix_event_rules_user_id"), TABLE, ["user_id"], unique=False)
    op.create_index("ix_event_rules_org_user_position", TABLE, ["org_id", "user_id", "position"], unique=False)
    if _postgres():
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {TABLE}_org_isolation ON {TABLE}
            USING (
              '*' = ANY(choregos_current_orgs())
              OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())
            )
            """
        )
        op.execute(
            f"""
            CREATE POLICY {TABLE}_owner_only ON {TABLE} AS RESTRICTIVE
            USING (
              '*' = ANY(choregos_current_orgs())
              OR user_id = choregos_utilisateur_courant()
            )
            """
        )


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_owner_only ON {TABLE}")
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index("ix_event_rules_org_user_position", table_name=TABLE)
    op.drop_index(op.f("ix_event_rules_user_id"), table_name=TABLE)
    op.drop_index(op.f("ix_event_rules_org_id"), table_name=TABLE)
    op.drop_table(TABLE)
