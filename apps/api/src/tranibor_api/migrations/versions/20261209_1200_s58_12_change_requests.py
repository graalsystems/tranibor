# SPDX-License-Identifier: Apache-2.0
"""A work item's change set: `change_requests` (S58-12, ADR 0275 §5)

One row per repository a work item changed, committed as soon as its pull request opens: unique
`(work_item_id, repository)`, and `(repo_path, branch)` indexed for the webhooks (ADR 0275 §9). Organisation
RLS, as every table holding an organisation's data.

Revision ID: 5d8b2f0c7e31
Revises: 4f6a8c0e2b71
Create Date: 2026-12-09 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5d8b2f0c7e31"
down_revision: str | None = "4f6a8c0e2b71"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "change_requests"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("work_item_id", sa.String(length=36), nullable=False),
        sa.Column("repository", sa.String(length=200), nullable=False),
        sa.Column("repo_path", sa.String(length=300), nullable=False),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("branch", sa.String(length=255), nullable=False),
        sa.Column("head", sa.String(length=64), nullable=True),
        sa.Column("pr_url", sa.String(length=500), nullable=True),
        sa.Column("pr_number", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("merged_sha", sa.String(length=64), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_change_requests_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_change_requests_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name=op.f("fk_change_requests_work_item_id_work_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_change_requests")),
        sa.UniqueConstraint("work_item_id", "repository", name="uq_change_requests_work_item_repository"),
    )
    op.create_index(op.f("ix_change_requests_org_id"), TABLE, ["org_id"], unique=False)
    op.create_index(op.f("ix_change_requests_project_id"), TABLE, ["project_id"], unique=False)
    op.create_index(op.f("ix_change_requests_work_item_id"), TABLE, ["work_item_id"], unique=False)
    op.create_index("ix_change_requests_repo_path_branch", TABLE, ["repo_path", "branch"], unique=False)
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


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index("ix_change_requests_repo_path_branch", table_name=TABLE)
    op.drop_index(op.f("ix_change_requests_work_item_id"), table_name=TABLE)
    op.drop_index(op.f("ix_change_requests_project_id"), table_name=TABLE)
    op.drop_index(op.f("ix_change_requests_org_id"), table_name=TABLE)
    op.drop_table(TABLE)
