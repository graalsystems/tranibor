# SPDX-License-Identifier: Apache-2.0
"""A work item's output is shared as a copy that remembers where it came from:
`artifact_heads.source_work_item_id` and `.owner_left_at`, `artifacts.source_version` (S95-11, ADR 0295 §14)

A person who reads a work item shares one of its outputs: they get a head of their own whose revisions are
copies of the work item's. `source_work_item_id` is the work item (the output's name is the head's), and
`source_version` the version of the output a revision copies. Both are null for an artifact an assistant
wrote. A person has one head per work item and output name (`uq_artifact_heads_owner_source_name`).
`owner_left_at` is when the owner of a copy lost their role in the organisation: what the retention counts
its delay from. Nothing else says it: a membership that ends is a row that is gone.

The foreign key cascades: a work item that is deleted, with its project or by its own row, takes the heads
copied from it, and a head takes its revisions, its grants and its read marks. Nothing the database still
holds is then readable; the bytes of the files are deleted first by whoever erases through the application
(`services.person_artifacts.erase_copies`).

The policies do not move: a copy is its owner's and its readers' like any head. What the database does not
decide is said in `docs/security.md`: that a work item marked after the share stops the reads.

The downgrade DELETES the heads copied from a work item, with their revisions, grants and read marks: the
release before knows nothing of the mark of the work item, and would go on serving a copy that must not be
read. The bytes of their files stay in the object store, under `orgs/<org>/people/`.

Revision ID: 8d4b2f6e1a35
Revises: 5e2a8c4d9f17
Create Date: 2026-12-14 11:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8d4b2f6e1a35"
down_revision: str | Sequence[str] | None = "5e2a8c4d9f17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HEADS = "artifact_heads"
REVISIONS = "artifacts"
CHILDREN = ("artifact_grants", "artifact_reads", REVISIONS)
COPIED = f"SELECT id FROM {HEADS} WHERE source_work_item_id IS NOT NULL"


def upgrade() -> None:
    with op.batch_alter_table(HEADS) as batch:
        batch.add_column(sa.Column("source_work_item_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            batch.f("fk_artifact_heads_source_work_item_id_work_items"),
            "work_items",
            ["source_work_item_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index(batch.f("ix_artifact_heads_source_work_item_id"), ["source_work_item_id"])
        batch.create_unique_constraint(
            "uq_artifact_heads_owner_source_name", ["owner_user_id", "source_work_item_id", "name"]
        )
        batch.add_column(sa.Column("owner_left_at", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table(REVISIONS) as batch:
        batch.add_column(sa.Column("source_version", sa.Integer(), nullable=True))


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # the rows of every organisation and of every person, under forced RLS (S39-27)
        op.execute("SELECT set_config('app.current_orgs', '*', true)")
    for table in CHILDREN:
        op.execute(f"DELETE FROM {table} WHERE head_id IN ({COPIED})")
    op.execute(f"DELETE FROM {HEADS} WHERE source_work_item_id IS NOT NULL")
    with op.batch_alter_table(REVISIONS) as batch:
        batch.drop_column("source_version")
    with op.batch_alter_table(HEADS) as batch:
        batch.drop_column("owner_left_at")
        batch.drop_constraint("uq_artifact_heads_owner_source_name", type_="unique")
        batch.drop_index(batch.f("ix_artifact_heads_source_work_item_id"))
        batch.drop_constraint(
            batch.f("fk_artifact_heads_source_work_item_id_work_items"), type_="foreignkey"
        )
        batch.drop_column("source_work_item_id")
