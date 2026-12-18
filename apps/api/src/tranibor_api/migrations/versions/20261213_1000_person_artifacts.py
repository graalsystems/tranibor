# SPDX-License-Identifier: Apache-2.0
"""A person holds artifacts: `artifact_heads`, `artifacts.head_id` (S95-02, ADR 0295 §2 and §3)

`artifact_heads` names an output a person holds; its revisions are rows of `artifacts` with `head_id` set and
no work item. `artifacts.work_item_id` becomes nullable, and a check holds exactly one of the two. A head's
revisions are unique on head and version.

On PostgreSQL `artifact_heads` is under forced RLS on the organisation, like every table, and under a
RESTRICTIVE policy that lets only the platform scope (`*`: the retention loop, the migrations) and the owner
read or write a head (as a personal space, ADR 0134 §1). A second RESTRICTIVE policy on `artifacts` says the
same of a head's revisions; a row held by a work item is not concerned.

The downgrade deletes the revisions held by a head, then the heads: a row with no work item cannot exist in
the former schema. The bytes of their files stay in the object store, under `orgs/<org>/people/`, for whoever
runs the instance to remove.

Revision ID: de5dfdbf3083
Revises: d2f7a9c40b18
Create Date: 2026-12-13 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "de5dfdbf3083"
down_revision: str | Sequence[str] | None = "d2f7a9c40b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HEADS = "artifact_heads"
REVISIONS = "artifacts"
HELD_BY_ONE = "(work_item_id IS NULL) <> (head_id IS NULL)"

HEAD_OWNER_ONLY = f"""
CREATE POLICY {HEADS}_owner_only ON {HEADS} AS RESTRICTIVE
USING (
  '*' = ANY(choregos_current_orgs())
  OR owner_user_id = choregos_utilisateur_courant()
)
"""

REVISION_OWNER_ONLY = f"""
CREATE POLICY {REVISIONS}_head_owner_only ON {REVISIONS} AS RESTRICTIVE
USING (
  '*' = ANY(choregos_current_orgs())
  OR head_id IS NULL
  OR EXISTS (
    SELECT 1 FROM {HEADS} h
    WHERE h.id = {REVISIONS}.head_id AND h.owner_user_id = choregos_utilisateur_courant()
  )
)
"""


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        HEADS,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=True),
        sa.Column("layout", sa.String(length=16), nullable=True),
        sa.Column("origin", sa.String(length=64), nullable=False),
        sa.Column("published_version", sa.Integer(), nullable=True),
        sa.Column("kept_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_artifact_heads_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_artifact_heads_owner_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_artifact_heads")),
        sa.UniqueConstraint("owner_user_id", "origin", "name", name="uq_artifact_heads_owner_origin_name"),
    )
    op.create_index(op.f("ix_artifact_heads_org_id"), HEADS, ["org_id"], unique=False)
    op.create_index(op.f("ix_artifact_heads_owner_user_id"), HEADS, ["owner_user_id"], unique=False)

    with op.batch_alter_table(REVISIONS) as batch:
        batch.alter_column("work_item_id", existing_type=sa.String(length=36), nullable=True)
        batch.add_column(sa.Column("head_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            batch.f("fk_artifacts_head_id_artifact_heads"), HEADS, ["head_id"], ["id"], ondelete="CASCADE"
        )
        batch.create_index(batch.f("ix_artifacts_head_id"), ["head_id"], unique=False)
        batch.create_unique_constraint("uq_artifacts_head_version", ["head_id", "version"])
        batch.create_check_constraint(batch.f("ck_artifacts_work_item_or_head"), HELD_BY_ONE)

    if _postgres():
        op.execute(f"ALTER TABLE {HEADS} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {HEADS} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {HEADS}_org_isolation ON {HEADS}
            USING (
              '*' = ANY(choregos_current_orgs())
              OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())
            )
            """
        )
        op.execute(HEAD_OWNER_ONLY)
        op.execute(REVISION_OWNER_ONLY)


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {REVISIONS}_head_owner_only ON {REVISIONS}")
        op.execute(f"DROP POLICY IF EXISTS {HEADS}_owner_only ON {HEADS}")
        op.execute(f"DROP POLICY IF EXISTS {HEADS}_org_isolation ON {HEADS}")
        # the rows of every organisation and of every person, under forced RLS (S39-27)
        op.execute("SELECT set_config('app.current_orgs', '*', true)")
    op.execute(f"DELETE FROM {REVISIONS} WHERE head_id IS NOT NULL")
    with op.batch_alter_table(REVISIONS) as batch:
        batch.drop_constraint(batch.f("ck_artifacts_work_item_or_head"), type_="check")
        batch.drop_constraint("uq_artifacts_head_version", type_="unique")
        batch.drop_index(batch.f("ix_artifacts_head_id"))
        batch.drop_constraint(batch.f("fk_artifacts_head_id_artifact_heads"), type_="foreignkey")
        batch.drop_column("head_id")
        batch.alter_column("work_item_id", existing_type=sa.String(length=36), nullable=False)
    op.drop_index(op.f("ix_artifact_heads_owner_user_id"), table_name=HEADS)
    op.drop_index(op.f("ix_artifact_heads_org_id"), table_name=HEADS)
    op.drop_table(HEADS)
