# SPDX-License-Identifier: Apache-2.0
"""What a work item waits for: `work_item_dependencies` (S96-02, ADR 0308 §1)

One row per work item another one waits for: the waiting work item, the one it waits for, their project, when
and who said so. The pair is unique and a work item never waits for itself; that both are of the row's project
and that no cycle forms is the writer's to refuse (`services/work_item_dependencies.py`). Row-level security
keyed on the project through `choregos_project_org`, as `work_item_responsibility` is, forced, with one policy
for every command: the list is replaced by a `PATCH`, so its rows are deleted as well as added.

A new table, no row written: nothing to scope. The downgrade drops it, and with it every dependency.

Revision ID: f1aec240a62d
Revises: 5d2f9c40b7e1
Create Date: 2026-12-17 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f1aec240a62d"
down_revision: str | None = "5d2f9c40b7e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "work_item_dependencies"
IN_SCOPE = (
    "('*' = ANY(choregos_current_orgs()) OR choregos_project_org(project_id) = ANY(choregos_current_orgs()))"
)


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("work_item_id", sa.String(length=36), nullable=False),
        sa.Column("blocked_by_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", sa.String(length=320), nullable=True),
        sa.CheckConstraint("work_item_id <> blocked_by_id", name=op.f(f"ck_{TABLE}_not_itself")),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f(f"fk_{TABLE}_project_id_projects"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name=op.f(f"fk_{TABLE}_work_item_id_work_items"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["blocked_by_id"],
            ["work_items.id"],
            name=op.f(f"fk_{TABLE}_blocked_by_id_work_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.UniqueConstraint("work_item_id", "blocked_by_id", name="uq_work_item_dependencies_pair"),
    )
    op.create_index(op.f(f"ix_{TABLE}_project_id"), TABLE, ["project_id"], unique=False)
    op.create_index(op.f(f"ix_{TABLE}_work_item_id"), TABLE, ["work_item_id"], unique=False)
    op.create_index(op.f(f"ix_{TABLE}_blocked_by_id"), TABLE, ["blocked_by_id"], unique=False)
    if not _postgres():
        return
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {TABLE}_org_isolation ON {TABLE} USING {IN_SCOPE} WITH CHECK {IN_SCOPE}")


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index(op.f(f"ix_{TABLE}_blocked_by_id"), table_name=TABLE)
    op.drop_index(op.f(f"ix_{TABLE}_work_item_id"), table_name=TABLE)
    op.drop_index(op.f(f"ix_{TABLE}_project_id"), table_name=TABLE)
    op.drop_table(TABLE)
