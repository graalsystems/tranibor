# SPDX-License-Identifier: Apache-2.0
"""When an organisation connector was last discovered, by a person or by the schedule (S90-19, ADR 0254 §4)

- `org_connectors.discovered_at`: the time of the connector's last discovery that its server answered. Null on
  every existing row: the schedule's first round discovers each connector once, which closes nothing an
  upgrade did not already pin (ADR 0254 §2). `last_check_at` is not reused: a connection test moves it too.

The downgrade drops the column; the schedule then discovers every connector again at its next round.

Revision ID: 5c8e1a3d7b42
Revises: 3b5d7f9a1c24 (approval conditions, S90-16)
Create Date: 2026-12-09 16:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5c8e1a3d7b42"
down_revision: str | None = "3b5d7f9a1c24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("org_connectors") as table:
        table.add_column(sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("org_connectors") as table:
        table.drop_column("discovered_at")
