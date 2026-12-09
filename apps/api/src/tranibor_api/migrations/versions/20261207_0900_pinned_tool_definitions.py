# SPDX-License-Identifier: Apache-2.0
"""A tool's definition is pinned whole, and a changed one is held for a person (S90-15, ADR 0254 §1-3)

- `connector_operations.definition_digest` and `definition`: the tool's whole definition in force (input
  schema, description, title, the four MCP hints) and its digest. Null on every existing row: the next
  discovery learns them without counting a drift (ADR 0254 §2), so an upgrade closes nothing.
- `connector_operations.pending_definition`: the definition a server changed to, held until a person reopens
  the operation naming its digest. Null on every existing row: nothing waits.

The downgrade drops the three columns; a held definition is lost with them, and the operation stays closed
(`forbidden`), as the drift left it.

Revision ID: 9e4b6d8f0a21
Revises: 7c2e4a6b8d10
Create Date: 2026-12-07 09:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "9e4b6d8f0a21"
down_revision: str | None = "7c2e4a6b8d10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("connector_operations") as table:
        table.add_column(sa.Column("definition_digest", sa.String(80), nullable=True))
        table.add_column(sa.Column("definition", Json(), nullable=True))
        table.add_column(sa.Column("pending_definition", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("connector_operations") as table:
        table.drop_column("pending_definition")
        table.drop_column("definition")
        table.drop_column("definition_digest")
