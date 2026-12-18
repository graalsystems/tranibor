# SPDX-License-Identifier: Apache-2.0
"""A task's output keeps one address: `artifact_heads.source_subscription_id` (S103-01, ADR 0335)

The output a task subscription delivers has one head owned by the subscriber: each run of the task that ends in
success copies its output there as the head's next revision. `source_subscription_id` names the subscription,
with no foreign key, so that the head outlives a subscription that is removed (which then writes no more); a
person has one head per subscription and output name (`uq_artifact_heads_owner_subscription_name`).

The policies do not move: such a head is its owner's and its readers' like any other.

The downgrade DELETES the heads a subscription wrote, with their revisions, grants and read marks: the release
before would take them for heads of a discussion that is gone, and its retention would erase them in any case.
The bytes of their files stay in the object store, under `orgs/<org>/people/`.

Revision ID: 3c6f1d8a2e47
Revises: b9e5009f7bca
Create Date: 2026-12-18 15:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3c6f1d8a2e47"
down_revision: str | Sequence[str] | None = "b9e5009f7bca"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HEADS = "artifact_heads"
CHILDREN = ("artifact_grants", "artifact_reads", "artifacts")
WRITTEN = f"SELECT id FROM {HEADS} WHERE source_subscription_id IS NOT NULL"


def upgrade() -> None:
    with op.batch_alter_table(HEADS) as batch:
        batch.add_column(sa.Column("source_subscription_id", sa.String(length=36), nullable=True))
        batch.create_index(batch.f("ix_artifact_heads_source_subscription_id"), ["source_subscription_id"])
        batch.create_unique_constraint(
            "uq_artifact_heads_owner_subscription_name", ["owner_user_id", "source_subscription_id", "name"]
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # the rows of every organisation and of every person, under forced RLS (S39-27)
        op.execute("SELECT set_config('app.current_orgs', '*', true)")
    for table in CHILDREN:
        op.execute(f"DELETE FROM {table} WHERE head_id IN ({WRITTEN})")
    op.execute(f"DELETE FROM {HEADS} WHERE source_subscription_id IS NOT NULL")
    with op.batch_alter_table(HEADS) as batch:
        batch.drop_constraint("uq_artifact_heads_owner_subscription_name", type_="unique")
        batch.drop_index(batch.f("ix_artifact_heads_source_subscription_id"))
        batch.drop_column("source_subscription_id")
