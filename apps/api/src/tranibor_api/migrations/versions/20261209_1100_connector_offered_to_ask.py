# SPDX-License-Identifier: Apache-2.0
"""A connector is opened to Ask: `org_connectors.offered_to_ask` (S63-118, ADR 0277)

An organisation administrator opens an MCP connector to the house assistant, which then offers its read
operations to every member's discussion, each member calling as themselves. The flag lives on the connector
beside its `availability`, because opening it lifts that availability for Ask's discussions.

A new column with a default, on an existing table: every existing connector stays closed to Ask, so nothing
changes until an administrator opens one. The downgrade drops the column, and with it which connectors were
open: Ask is then offered none, as before.

Revision ID: 3d8f1b6a4c92
Revises: 7c2e4a6b8d10
Create Date: 2026-12-09 11:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3d8f1b6a4c92"
down_revision: str | None = "7c2e4a6b8d10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.add_column(
            sa.Column("offered_to_ask", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.drop_column("offered_to_ask")
