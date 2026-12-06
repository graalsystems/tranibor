# SPDX-License-Identifier: Apache-2.0
"""The chat door's journal: `chat_events` (S89-64, ADR 0271 §5, §7 and §8)

One row per addressee of a verified delivery, or one per delivery refused, ignored or replayed: the
outcome, never the payload. Forced RLS of the organisation.

Revision ID: 7c3d9e1a5b64
Revises: 7c3e9a15d2b8
Create Date: 2026-12-05 11:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7c3d9e1a5b64"
down_revision: str | None = "7c3e9a15d2b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        "chat_events",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("connector", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("event_id", sa.String(length=255), nullable=True),
        sa.Column("kind", sa.String(length=24), nullable=True),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("rule_id", sa.String(length=36), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_chat_events_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_chat_events_user_id_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_events")),
    )
    op.create_index(op.f("ix_chat_events_org_id"), "chat_events", ["org_id"], unique=False)
    op.create_index(
        "ix_chat_events_org_user_received", "chat_events", ["org_id", "user_id", "received_at"], unique=False
    )
    if _postgres():
        op.execute("ALTER TABLE chat_events ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE chat_events FORCE ROW LEVEL SECURITY")
        op.execute(
            """
            CREATE POLICY chat_events_org_isolation ON chat_events
            USING (
              '*' = ANY(choregos_current_orgs())
              OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())
            )
            """
        )


def downgrade() -> None:
    if _postgres():
        op.execute("DROP POLICY IF EXISTS chat_events_org_isolation ON chat_events")
    op.drop_index("ix_chat_events_org_user_received", table_name="chat_events")
    op.drop_index(op.f("ix_chat_events_org_id"), table_name="chat_events")
    op.drop_table("chat_events")
