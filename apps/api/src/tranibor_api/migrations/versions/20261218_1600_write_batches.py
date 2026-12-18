# SPDX-License-Identifier: Apache-2.0
"""A recipe's run proposes its writes as one batch: `write_batches`, `write_batch_lines` (S102-04, ADR 0334 §4)

A batch holds the writes one run of a recipe called, never sent during the run, then proposed once to its owner,
who confirms or refuses it; a line is one write, with the source's key the script gave, the `action_key` derived
from the recipe, and the governed action that played it once confirmed. Under forced RLS on the organisation, and
a RESTRICTIVE policy that lets only the platform scope (the run's calls, the task loop's expiry) and the batch's
owner read or write a row, as `artifact_schedules`. They go with their work item and with their owner. The
downgrade drops both tables and loses the batches; the actions they played stay.

Revision ID: 6c1d4e8a2f70
Revises: 4f2c8a91d6e3
Create Date: 2026-12-18 16:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "6c1d4e8a2f70"
down_revision: str | None = "4f2c8a91d6e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BATCHES = "write_batches"
LINES = "write_batch_lines"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _stamps() -> list[sa.Column[object]]:
    return [
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def _owned(table: str) -> list[sa.ForeignKeyConstraint]:
    return [
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f(f"fk_{table}_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], name=op.f(f"fk_{table}_owner_user_id_users"), ondelete="CASCADE"
        ),
    ]


def _policies(table: str) -> None:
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
        CREATE POLICY {table}_owner ON {table} AS RESTRICTIVE
        USING (
          '*' = ANY(choregos_current_orgs())
          OR owner_user_id = choregos_utilisateur_courant()
        )
        """
    )


def upgrade() -> None:
    op.create_table(
        BATCHES,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("work_item_id", sa.String(length=36), nullable=False),
        sa.Column("run_id", sa.String(length=64), nullable=False),
        sa.Column("recipe_digest", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="recording", nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("overflowed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("proposed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.String(length=320), nullable=True),
        *_stamps(),
        *_owned(BATCHES),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f(f"fk_{BATCHES}_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name=op.f(f"fk_{BATCHES}_work_item_id_work_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{BATCHES}")),
        sa.UniqueConstraint("run_id", name="uq_write_batches_run"),
    )
    for column in ("org_id", "owner_user_id", "work_item_id"):
        op.create_index(op.f(f"ix_{BATCHES}_{column}"), BATCHES, [column], unique=False)
    op.create_table(
        LINES,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("batch_id", sa.String(length=36), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("connector", sa.String(length=128), nullable=False),
        sa.Column("operation", sa.String(length=128), nullable=False),
        sa.Column("arguments", Json(), nullable=False),
        sa.Column("key", sa.String(length=256), nullable=False),
        sa.Column("action_key", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="proposed", nullable=False),
        sa.Column("action_id", sa.String(length=36), nullable=True),
        sa.Column("sentence", sa.Text(), nullable=True),
        *_stamps(),
        *_owned(LINES),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["write_batches.id"],
            name=op.f(f"fk_{LINES}_batch_id_write_batches"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{LINES}")),
        sa.UniqueConstraint("batch_id", "position", name="uq_write_batch_lines_position"),
        sa.UniqueConstraint("batch_id", "action_key", name="uq_write_batch_lines_key"),
    )
    for column in ("org_id", "batch_id", "action_key"):
        op.create_index(op.f(f"ix_{LINES}_{column}"), LINES, [column], unique=False)
    if _postgres():
        _policies(BATCHES)
        _policies(LINES)


def downgrade() -> None:
    if _postgres():
        for table in (LINES, BATCHES):
            op.execute(f"DROP POLICY IF EXISTS {table}_owner ON {table}")
            op.execute(f"DROP POLICY IF EXISTS {table}_org_isolation ON {table}")
    for column in ("action_key", "batch_id", "org_id"):
        op.drop_index(op.f(f"ix_{LINES}_{column}"), table_name=LINES)
    op.drop_table(LINES)
    for column in ("work_item_id", "owner_user_id", "org_id"):
        op.drop_index(op.f(f"ix_{BATCHES}_{column}"), table_name=BATCHES)
    op.drop_table(BATCHES)
