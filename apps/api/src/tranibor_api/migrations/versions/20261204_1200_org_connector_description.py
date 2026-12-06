# SPDX-License-Identifier: Apache-2.0
"""An installed connector has a description, and keeps what its MCP server said of itself (OR-1204-22)

`org_connectors.description`: one sentence of what the connector is for, written by the organisation's
administrator or copied from the MCP catalogue entry it was installed from. `org_connectors.server_info`:
the `serverInfo` of the server's last discovery (its name, title, version, description). Both are nullable
and nothing is backfilled: the console falls back on the plugin's or the server's own description.

Revision ID: 7e2b4c9d1f36
Revises: 5c7e9a1b3d24
Create Date: 2026-12-04 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7e2b4c9d1f36"
down_revision: str | None = "5c7e9a1b3d24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.add_column(sa.Column("description", sa.Text(), nullable=True))
        batch.add_column(sa.Column("server_info", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.drop_column("server_info")
        batch.drop_column("description")
