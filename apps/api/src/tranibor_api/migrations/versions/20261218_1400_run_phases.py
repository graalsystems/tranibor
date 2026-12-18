# SPDX-License-Identifier: Apache-2.0
"""A run's phases are measured (S101-01, ADR 0326): `runs.admitted_at`, `runs.ready_at`, `runs.settled_at`

A run's `started_at` is written when the run is created, before an executor with a queue admits it: its duration
mixed its wait for a slot with its work. Three instants are added beside it (`started_at` stays, as the run's
`queued_at`): when the executor gave the run a slot, when its runner first called the platform, and when its
outcome was applied to its work item.

No backfill: nothing measured these instants for the runs before this revision, and a guessed value would read as
a measure. They stay null, and the API serves their phases as unknown. The downgrade drops the three columns and
loses what they measured.

Revision ID: b9e5009f7bca
Revises: 7b179d117f17
Create Date: 2026-12-18 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b9e5009f7bca"
down_revision: str | None = "7b179d117f17"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = ("admitted_at", "ready_at", "settled_at")


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        for name in COLUMNS:
            batch.add_column(sa.Column(name, sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        for name in reversed(COLUMNS):
            batch.drop_column(name)
