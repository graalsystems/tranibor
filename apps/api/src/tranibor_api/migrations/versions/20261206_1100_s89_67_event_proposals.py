# SPDX-License-Identifier: Apache-2.0
"""A proposal an event rule made: `event_proposals` (S89-67, ADR 0273 §11)

Organisation RLS, and a RESTRICTIVE owner-only policy (as `event_rules`): only the owner, and the platform,
read or write a proposal.

Revision ID: b3f1d7a29c58
Revises: 9e4a2c6b8d10
Create Date: 2026-12-06 11:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "b3f1d7a29c58"
down_revision: str | None = "9e4a2c6b8d10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "event_proposals"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("rule_id", sa.String(length=36), nullable=False),
        sa.Column("connector", sa.String(length=64), nullable=False),
        sa.Column("event_id", sa.String(length=255), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("workflow", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("fields", Json(), nullable=False),
        sa.Column("permalink", sa.String(length=2048), nullable=True),
        sa.Column("status", sa.String(length=12), server_default="proposed", nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("work_item_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_event_proposals_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_event_proposals_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_event_proposals_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event_proposals")),
        sa.UniqueConstraint("user_id", "rule_id", "connector", "event_id", name="uq_event_proposals_event"),
    )
    op.create_index(op.f("ix_event_proposals_org_id"), TABLE, ["org_id"], unique=False)
    op.create_index(op.f("ix_event_proposals_user_id"), TABLE, ["user_id"], unique=False)
    op.create_index(op.f("ix_event_proposals_project_id"), TABLE, ["project_id"], unique=False)
    op.create_index("ix_event_proposals_org_user_status", TABLE, ["org_id", "user_id", "status"], unique=False)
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
    op.drop_index("ix_event_proposals_org_user_status", table_name=TABLE)
    op.drop_index(op.f("ix_event_proposals_project_id"), table_name=TABLE)
    op.drop_index(op.f("ix_event_proposals_user_id"), table_name=TABLE)
    op.drop_index(op.f("ix_event_proposals_org_id"), table_name=TABLE)
    op.drop_table(TABLE)
