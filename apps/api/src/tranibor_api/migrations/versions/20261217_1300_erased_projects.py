# SPDX-License-Identifier: Apache-2.0
"""A project erased for good keeps its slug: `erased_projects` (ADR 0313)

One row per erased project: the organisation, the slug no new project may take, the name and old id, who erased
it and when. Under forced row-level security, isolated by organisation. No row is written by the migration.
The downgrade drops the table, and with it the slugs it kept: an erased project's slug becomes free again.

Revision ID: 7c3e1a9d5f20
Revises: f1aec240a62d
Create Date: 2026-12-17 13:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7c3e1a9d5f20"
down_revision: str | None = "f1aec240a62d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "erased_projects"
PLATFORM = "'*' = ANY(choregos_current_orgs())"
ORG = f"{PLATFORM} OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("erased_by", sa.String(length=200), nullable=True),
        sa.Column("erased_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_erased_projects_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_erased_projects")),
        sa.UniqueConstraint("org_id", "slug", name="uq_erased_projects_org_slug"),
    )
    op.create_index(op.f("ix_erased_projects_org_id"), TABLE, ["org_id"], unique=False)
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {TABLE}_org_isolation ON {TABLE} USING ({ORG}) WITH CHECK ({ORG})")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index(op.f("ix_erased_projects_org_id"), table_name=TABLE)
    op.drop_table(TABLE)
