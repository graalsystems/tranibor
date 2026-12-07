# SPDX-License-Identifier: Apache-2.0
"""Personal notices: `personal_notices` and `notice_channels` (S89-68, ADR 0246 §1, §4)

The outbox of what a person is told in person, unique on (user, kind, reference), and each person's order of
channels. Both under forced row-level security on the organisation, plus a RESTRICTIVE owner-only policy (as
`connected_accounts`): only the platform scope and the person read a row; no administrator does.
The downgrade drops both tables: the notices not yet delivered and the people's orders are lost.

Revision ID: c4d8a1e6f3b7
Revises: 7d3a9c41e6b2
Create Date: 2026-12-05 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "c4d8a1e6f3b7"
down_revision: str | None = "7d3a9c41e6b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("personal_notices", "notice_channels")


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _common() -> list[Any]:
    return [
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
    ]


def _tail(table: str) -> list[Any]:
    return [
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f(f"fk_{table}_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f(f"fk_{table}_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def upgrade() -> None:
    op.create_table(
        "personal_notices",
        *_common(),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("reference", sa.String(length=200), nullable=False),
        sa.Column("payload", Json(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="queued", nullable=False),
        sa.Column("channel_index", sa.Integer(), server_default="0", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcomes", Json(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        *_tail("personal_notices"),
        sa.UniqueConstraint("user_id", "kind", "reference", name="uq_personal_notices_person_kind_reference"),
    )
    op.create_index(op.f("ix_personal_notices_org_id"), "personal_notices", ["org_id"], unique=False)
    op.create_index(op.f("ix_personal_notices_user_id"), "personal_notices", ["user_id"], unique=False)
    op.create_index("ix_personal_notices_due", "personal_notices", ["status", "next_attempt_at"])
    op.create_table(
        "notice_channels",
        *_common(),
        sa.Column("channels", Json(), nullable=False),
        *_tail("notice_channels"),
        sa.UniqueConstraint("org_id", "user_id", name="uq_notice_channels_member"),
    )
    op.create_index(op.f("ix_notice_channels_org_id"), "notice_channels", ["org_id"], unique=False)
    op.create_index(op.f("ix_notice_channels_user_id"), "notice_channels", ["user_id"], unique=False)
    if _postgres():
        for table in TABLES:
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
            op.execute(
                f"""
                CREATE POLICY {table}_org_isolation ON {table}
                USING (
                  '*' = ANY(choregos_current_orgs())
                  OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())
                )
                """
            )
            op.execute(
                f"""
                CREATE POLICY {table}_owner_only ON {table} AS RESTRICTIVE
                USING (
                  '*' = ANY(choregos_current_orgs())
                  OR user_id = choregos_utilisateur_courant()
                )
                """
            )


def downgrade() -> None:
    if _postgres():
        for table in TABLES:
            op.execute(f"DROP POLICY IF EXISTS {table}_owner_only ON {table}")
            op.execute(f"DROP POLICY IF EXISTS {table}_org_isolation ON {table}")
    op.drop_table("notice_channels")
    op.drop_table("personal_notices")
