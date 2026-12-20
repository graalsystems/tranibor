# SPDX-License-Identifier: Apache-2.0
"""A delegation may cover an automation: `delegations.artifact_id`, `delegations.script_digest` (S102-12,
ADR 0338 §2)

A person's standing delegation of one automation (a person's artifact whose recipe names tools): the artifact,
and the digest of the script of the revision it covers. Its `installation_id` is the assistant whose `make`
task runs the recipe and its `task` is `make`; its `needs` are the recipe's reads made in a person's mode. Both
columns are null on every existing row: a task's delegation is unchanged. The table keeps its forced RLS and its
owner-only policy. A delegation goes with its artifact (the console revokes it first, so that its sealed offline
token goes too). The downgrade deletes the automations' delegations: their sealed offline tokens stay in
`org_secrets` until their organisation is deleted, as the table's own downgrade leaves them.

Revision ID: 5a8c2e4f6b13
Revises: 7c2e5a9d4b18
Create Date: 2026-12-20 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5a8c2e4f6b13"
down_revision: str | None = "7c2e5a9d4b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "delegations"


def upgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(sa.Column("artifact_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("script_digest", sa.String(length=71), nullable=True))
        batch.create_foreign_key(
            batch.f("fk_delegations_artifact_id_artifact_heads"),
            "artifact_heads",
            ["artifact_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index(batch.f("ix_delegations_artifact_id"), ["artifact_id"], unique=False)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # the rows of every organisation and of every person, under forced RLS (S39-27)
        op.execute("SELECT set_config('app.current_orgs', '*', true)")
    op.execute(f"DELETE FROM {TABLE} WHERE artifact_id IS NOT NULL")
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_index(batch.f("ix_delegations_artifact_id"))
        batch.drop_constraint(batch.f("fk_delegations_artifact_id_artifact_heads"), type_="foreignkey")
        batch.drop_column("script_digest")
        batch.drop_column("artifact_id")
