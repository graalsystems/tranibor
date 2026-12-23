# SPDX-License-Identifier: Apache-2.0
"""When an opened host was last called: `org_egress_rules.last_called_at`

The network activity covers the agents' runs only: nothing said when the API or a worker last called a host,
so an administrator could not tell one that serves from one left open. `calls_recorded_since` says from when
the calls are written down: the rules that exist start now, so that "no call" never reads as "never called".
The downgrade drops both columns.

Revision ID: 5d1f8b3c9e27
Revises: 8c2e4a6f0b13
Create Date: 2026-12-23 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5d1f8b3c9e27"
down_revision: str | None = "8c2e4a6f0b13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "org_egress_rules"


def upgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(sa.Column("last_called_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("calls_recorded_since", sa.DateTime(timezone=True), nullable=True))
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Forced RLS: the application role sees no row without this (S39-27, S40-22e).
        bind.execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))
    bind.execute(sa.text("UPDATE org_egress_rules SET calls_recorded_since = CURRENT_TIMESTAMP"))


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("calls_recorded_since")
        batch.drop_column("last_called_at")
