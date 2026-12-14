# SPDX-License-Identifier: Apache-2.0
"""A person's artifact remembers the installation that wrote it: `artifact_heads.installation_id` (S95-08,
ADR 0295 §12)

The erasures of ADR 0133 §6 are an installation's: by user, what belongs to a person in ONE installation; by
subject, what one installation read about a subject. A head names the discussion that first wrote it
(`origin`), and a kept head outlives that discussion: once it is gone nothing said which installation the
head came from, so neither erasure could find it. `installation_id` says it, as text with no foreign key,
like `agent_sessions.installation_id`. Null for a head no discussion wrote.

The upgrade fills it for the heads whose discussion still exists and is their owner's. A head kept before
this migration whose discussion is already gone stays null: no erasure by user reaches it, its owner erases
it (`DELETE /artifacts/{id}`). Nothing was released with such a head.

The column changes nothing the row-level policies say: it lives on rows the policies of `artifact_heads`
already cover. The downgrade drops it.

Revision ID: 5e2a8c4d9f17
Revises: 3b9d5f7a1c84
Create Date: 2026-12-14 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5e2a8c4d9f17"
down_revision: str | Sequence[str] | None = "3b9d5f7a1c84"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HEADS = "artifact_heads"

FILL = f"""
UPDATE {HEADS} SET installation_id = (
  SELECT s.installation_id FROM agent_sessions s
  WHERE s.id = {HEADS}.origin AND s.user_id = {HEADS}.owner_user_id AND s.kind = 'conversation'
)
"""


def upgrade() -> None:
    with op.batch_alter_table(HEADS) as batch:
        batch.add_column(sa.Column("installation_id", sa.String(length=36), nullable=True))
        batch.create_index(batch.f("ix_artifact_heads_installation_id"), ["installation_id"], unique=False)
    if op.get_bind().dialect.name == "postgresql":
        # the heads of every organisation and of every person, under forced RLS (S39-27)
        op.execute("SELECT set_config('app.current_orgs', '*', true)")
    op.execute(FILL)


def downgrade() -> None:
    with op.batch_alter_table(HEADS) as batch:
        batch.drop_index(batch.f("ix_artifact_heads_installation_id"))
        batch.drop_column("installation_id")
