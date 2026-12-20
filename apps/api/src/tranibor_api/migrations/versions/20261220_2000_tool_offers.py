# SPDX-License-Identifier: Apache-2.0
"""A tool is offered to groups, and a member takes their own copy: `tool_offers` and
`artifact_heads.taken_offer_id` (S102-11, ADR 0338 §1)

An offer names one revision of a person's automation (its recipe kept whole), the groups that may take it, a
description, and its state (`pending`, `approved`, `refused`, `withdrawn`, `revoked`). Under forced RLS on the
organisation, as every organisation's table: the owner, its administrators and its members read it through
the API, which decides who sees what. A member's copy is a head of their own whose `taken_offer_id` names the
offer it follows; null on every existing row. The downgrade drops both: a copy is then an automation like any
other, with no offer to follow.

Revision ID: 4b8e2c6a9d13
Revises: 5a8c2e4f6b13
Create Date: 2026-12-20 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "4b8e2c6a9d13"
down_revision: str | None = "5a8c2e4f6b13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "tool_offers"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("artifact_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("script_digest", sa.String(length=80), nullable=False),
        sa.Column("recipe", Json(), nullable=False),
        sa.Column("params", Json(), nullable=False),
        sa.Column("groups", Json(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("installation_id", sa.String(length=36), nullable=True),
        sa.Column("state", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("decided_by", sa.String(length=320), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f(f"fk_{TABLE}_org_id_organizations"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], name=op.f(f"fk_{TABLE}_owner_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    for column in ("org_id", "owner_user_id", "artifact_id"):
        op.create_index(op.f(f"ix_{TABLE}_{column}"), TABLE, [column], unique=False)
    with op.batch_alter_table("artifact_heads") as batch:
        batch.add_column(sa.Column("taken_offer_id", sa.String(length=36), nullable=True))
        batch.create_index(batch.f("ix_artifact_heads_taken_offer_id"), ["taken_offer_id"], unique=False)
    if op.get_bind().dialect.name == "postgresql":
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


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    with op.batch_alter_table("artifact_heads") as batch:
        batch.drop_index(batch.f("ix_artifact_heads_taken_offer_id"))
        batch.drop_column("taken_offer_id")
    for column in ("artifact_id", "owner_user_id", "org_id"):
        op.drop_index(op.f(f"ix_{TABLE}_{column}"), table_name=TABLE)
    op.drop_table(TABLE)
