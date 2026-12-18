# SPDX-License-Identifier: Apache-2.0
"""What a workflow published of a work item's output through one person, and what that person took back:
`output_publications` (S95-12, ADR 0295 §14)

One row per work item, output name and owner of the copy. `workflow` names the workflow that publishes through
this owner, `version` the latest version of the work item's output it published, `withdrawn` the subjects the
owner stopped sharing with by hand (`<subject type>:<subject>`, and `*` once they stopped altogether): a
workflow reads it before it shares, and never undoes it.

The row names the work item, the person and the output, never the copy (`artifact_heads`): a copy its owner
erased must leave the mark of that gesture behind. Both foreign keys cascade: it goes with the work item and
with the person.

On PostgreSQL it is its owner's alone, like the grants they made: a permissive policy by organisation, and a
restrictive one that lets only the platform scope and the owner read and write it.

The downgrade drops the table: the release before publishes nothing by itself, and has no use for it. What was
published stays shared, as its owner's artifacts are.

Revision ID: 5e9a3c7d1b48
Revises: 8d4b2f6e1a35
Create Date: 2026-12-14 15:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5e9a3c7d1b48"
down_revision: str | Sequence[str] | None = "8d4b2f6e1a35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "output_publications"
PLATFORM = "'*' = ANY(choregos_current_orgs())"
ORG = f"{PLATFORM} OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())"
OWNER = f"{PLATFORM} OR owner_user_id = choregos_utilisateur_courant()"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("work_item_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("workflow", sa.String(length=128), nullable=True),
        sa.Column("version", sa.Integer(), nullable=True),
        sa.Column("withdrawn", sa.JSON(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_output_publications_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_output_publications_owner_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name=op.f("fk_output_publications_work_item_id_work_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_output_publications")),
        sa.UniqueConstraint("work_item_id", "name", "owner_user_id", name="uq_output_publications_owner"),
    )
    op.create_index(op.f("ix_output_publications_org_id"), TABLE, ["org_id"], unique=False)
    op.create_index(op.f("ix_output_publications_owner_user_id"), TABLE, ["owner_user_id"], unique=False)
    op.create_index(op.f("ix_output_publications_work_item_id"), TABLE, ["work_item_id"], unique=False)
    if not _postgres():
        return
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {TABLE}_org_isolation ON {TABLE} USING ({ORG})")
    op.execute(
        f"CREATE POLICY {TABLE}_owner_only ON {TABLE} AS RESTRICTIVE USING ({OWNER}) WITH CHECK ({OWNER})"
    )


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_owner_only ON {TABLE}")
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index(op.f("ix_output_publications_work_item_id"), table_name=TABLE)
    op.drop_index(op.f("ix_output_publications_owner_user_id"), table_name=TABLE)
    op.drop_index(op.f("ix_output_publications_org_id"), table_name=TABLE)
    op.drop_table(TABLE)
