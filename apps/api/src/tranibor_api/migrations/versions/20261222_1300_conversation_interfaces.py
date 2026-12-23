# SPDX-License-Identifier: Apache-2.0
"""An MCP server's own interfaces in discussions (ADR 0353)

`connector_operations.interface`: what a tool announces of its interface (`{resource_uri, visibility}`), read
again at each discovery; null until then, and for a tool that has none. `conversation_interfaces`: a call whose
tool has one, with its arguments and its result, what the interface is fed with. Under forced RLS on the
organisation, and on PostgreSQL a RESTRICTIVE policy lets only the platform scope and the person it belongs to
read it; erased with the discussion. Additive; the downgrade drops both and the interfaces of past answers.

Revision ID: a3f7c1e95b42
Revises: d5a81f3c9e27
Create Date: 2026-12-22 13:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "a3f7c1e95b42"
down_revision: str | None = "d5a81f3c9e27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "conversation_interfaces"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    with op.batch_alter_table("connector_operations") as batch:
        batch.add_column(sa.Column("interface", Json(), nullable=True))
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=200), nullable=False),
        sa.Column("connector", sa.String(length=64), nullable=False),
        sa.Column("operation", sa.String(length=128), nullable=False),
        sa.Column("resource_uri", sa.String(length=1000), nullable=False),
        sa.Column("arguments", Json(), nullable=False),
        sa.Column("result", Json(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_conversation_interfaces_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["agent_sessions.id"],
            name=op.f("fk_conversation_interfaces_conversation_id_agent_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversation_interfaces")),
    )
    for column in ("org_id", "conversation_id", "user_id"):
        op.create_index(op.f(f"ix_conversation_interfaces_{column}"), TABLE, [column], unique=False)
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
            CREATE POLICY {TABLE}_owner ON {TABLE} AS RESTRICTIVE
            USING ('*' = ANY(choregos_current_orgs()) OR user_id = choregos_utilisateur_courant())
            """
        )


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_owner ON {TABLE}")
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    for column in ("user_id", "conversation_id", "org_id"):
        op.drop_index(op.f(f"ix_conversation_interfaces_{column}"), table_name=TABLE)
    op.drop_table(TABLE)
    with op.batch_alter_table("connector_operations") as batch:
        batch.drop_column("interface")
