# SPDX-License-Identifier: Apache-2.0
"""A connector instance reserved to one project, under the name its workflows use (S112-04, ADR 0393):
`org_connectors.exclusive_project_id` and `serves_as`, unique together.

Additive: nothing is reserved until somebody uses the fields. An older replica ignores both and would serve a
reserved connector as any `selected_projects` one with no project turned on, so to no project.

Revision ID: b41d7c09e6a2
Revises: 8d2f4a6c1b90
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "b41d7c09e6a2"
down_revision: str | None = "8d2f4a6c1b90"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.add_column(sa.Column("exclusive_project_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("serves_as", sa.String(length=64), nullable=True))
        batch.create_foreign_key(
            "fk_org_connectors_exclusive_project",
            "projects",
            ["exclusive_project_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_unique_constraint(
            "uq_org_connectors_exclusive_serves_as", ["exclusive_project_id", "serves_as"]
        )


def downgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.drop_constraint("uq_org_connectors_exclusive_serves_as", type_="unique")
        batch.drop_constraint("fk_org_connectors_exclusive_project", type_="foreignkey")
        batch.drop_column("serves_as")
        batch.drop_column("exclusive_project_id")
