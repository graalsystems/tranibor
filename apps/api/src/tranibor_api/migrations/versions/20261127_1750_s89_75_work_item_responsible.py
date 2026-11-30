# SPDX-License-Identifier: Apache-2.0
"""A work item has a responsible person, with a history (S89-75, ADR 0247 §1 and §5)

`work_items` gains four columns, null on every existing row (nobody holds a work item born before this
revision): `responsible_user_id` (a user, `RESTRICT`: a person who holds a work item is released before
they go), `responsible_state` (`offered` or `accepted`), `responsible_since` and `responsible_source` (the
door or the gesture that named the holder). A check keeps the four null together, and two keep the state
and the source within their values. `initiated_by`, `reporter` and `created_by` are not touched.

`work_item_responsibility` keeps one row per change of holder: the work item and its project, from whom, to
whom, the state and the source the change gave, the gesture, the reason, who made it, through which
credential (`via`) and when. Row-level security, as `work_items` has it, keyed on the project through
`choregos_project_org`, so a personal space's history is hidden from another person as the space is
(ADR 0134); forced, and with two policies only:

- `work_item_responsibility_org_isolation`, `FOR SELECT`: the session's scope holds the project's
  organisation, or is the platform's (`*`);
- `work_item_responsibility_append`, `FOR INSERT`, the same condition as its `WITH CHECK`.

No policy lets the API's role update or delete a row: under forced row-level security an `UPDATE` or a
`DELETE` reaches none, whatever the scope. A work item's or a project's deletion still takes its rows
(their foreign keys' cascade, which row-level security does not filter).

A new table and new columns, no row written: nothing to scope. The downgrade drops the table, and with it
the whole history, then the four columns, and with them who holds each work item.

Revision ID: 44d3e4e20337
Revises: 7be4e144da68
Create Date: 2026-11-27 17:50:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "44d3e4e20337"
down_revision: str | None = "7be4e144da68"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "work_item_responsibility"
STATES = "('offered', 'accepted')"
SOURCES = "('door', 'claim', 'handover', 'assign', 'tracker', 'trigger', 'launch', 'event')"
NAMED = (
    "(responsible_user_id IS NULL) = (responsible_state IS NULL)"
    " AND (responsible_user_id IS NULL) = (responsible_since IS NULL)"
    " AND (responsible_user_id IS NULL) = (responsible_source IS NULL)"
)
IN_SCOPE = (
    "('*' = ANY(choregos_current_orgs()) OR choregos_project_org(project_id) = ANY(choregos_current_orgs()))"
)
READ = f"CREATE POLICY {TABLE}_org_isolation ON {TABLE} FOR SELECT USING {IN_SCOPE}"
APPEND = f"CREATE POLICY {TABLE}_append ON {TABLE} FOR INSERT WITH CHECK {IN_SCOPE}"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    with op.batch_alter_table("work_items") as batch:
        batch.add_column(sa.Column("responsible_user_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("responsible_state", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("responsible_since", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("responsible_source", sa.String(length=16), nullable=True))
        batch.create_foreign_key(
            batch.f("fk_work_items_responsible_user_id_users"),
            "users",
            ["responsible_user_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_index(
            batch.f("ix_work_items_responsible_user_id"), ["responsible_user_id"], unique=False
        )
        batch.create_check_constraint(batch.f("ck_work_items_responsible_named"), NAMED)
        batch.create_check_constraint(
            batch.f("ck_work_items_responsible_state"), f"responsible_state IN {STATES}"
        )
        batch.create_check_constraint(
            batch.f("ck_work_items_responsible_source"), f"responsible_source IN {SOURCES}"
        )

    op.create_table(
        TABLE,
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("work_item_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("from_user_id", sa.String(length=36), nullable=True),
        sa.Column("to_user_id", sa.String(length=36), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=True),
        sa.Column("gesture", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("by_user_id", sa.String(length=36), nullable=True),
        sa.Column("via", sa.String(length=32), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("(to_user_id IS NULL) = (state IS NULL)", name=op.f(f"ck_{TABLE}_named_state")),
        sa.CheckConstraint(f"state IN {STATES}", name=op.f(f"ck_{TABLE}_state")),
        sa.CheckConstraint(f"source IN {SOURCES}", name=op.f(f"ck_{TABLE}_source")),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name=op.f(f"fk_{TABLE}_work_item_id_work_items"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f(f"fk_{TABLE}_project_id_projects"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["from_user_id"], ["users.id"], name=op.f(f"fk_{TABLE}_from_user_id_users"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["to_user_id"], ["users.id"], name=op.f(f"fk_{TABLE}_to_user_id_users"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["by_user_id"], ["users.id"], name=op.f(f"fk_{TABLE}_by_user_id_users"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(op.f(f"ix_{TABLE}_project_id"), TABLE, ["project_id"], unique=False)
    op.create_index(f"ix_{TABLE}_item_at", TABLE, ["work_item_id", "at"], unique=False)
    if not _postgres():
        return
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(READ)
    op.execute(APPEND)


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_append ON {TABLE}")
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index(f"ix_{TABLE}_item_at", table_name=TABLE)
    op.drop_index(op.f(f"ix_{TABLE}_project_id"), table_name=TABLE)
    op.drop_table(TABLE)
    with op.batch_alter_table("work_items") as batch:
        batch.drop_constraint(batch.f("ck_work_items_responsible_source"), type_="check")
        batch.drop_constraint(batch.f("ck_work_items_responsible_state"), type_="check")
        batch.drop_constraint(batch.f("ck_work_items_responsible_named"), type_="check")
        batch.drop_index(batch.f("ix_work_items_responsible_user_id"))
        batch.drop_constraint(batch.f("fk_work_items_responsible_user_id_users"), type_="foreignkey")
        batch.drop_column("responsible_source")
        batch.drop_column("responsible_since")
        batch.drop_column("responsible_state")
        batch.drop_column("responsible_user_id")
