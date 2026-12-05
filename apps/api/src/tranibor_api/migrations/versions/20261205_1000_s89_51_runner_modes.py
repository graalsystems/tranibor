# SPDX-License-Identifier: Apache-2.0
"""A person's runner says which modes it runs, and placement follows them (S89-51, ADR 0240 §10)

`outpost_instances` gains `run_modes`, the modes a runner's machine announced at its last poll (`docker`,
`native`; `OutpostRunner.modes`), written by the poll. Empty on every existing row: a machine that announced
none is a docker machine, the only mode there was. The table's row-level security is unchanged: the column is
read and written under the policy the table already has. The downgrade drops it, and placement then sees
every runner as a docker runner.

Revision ID: 5b1c8e2f7a40
Revises: 183e4ef669ae
Create Date: 2026-12-05 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "5b1c8e2f7a40"
down_revision: str | None = "183e4ef669ae"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("outpost_instances") as batch:
        batch.add_column(sa.Column("run_modes", Json(), nullable=False, server_default="[]"))


def downgrade() -> None:
    with op.batch_alter_table("outpost_instances") as batch:
        batch.drop_column("run_modes")
