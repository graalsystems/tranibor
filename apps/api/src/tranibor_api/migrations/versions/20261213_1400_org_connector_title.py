# SPDX-License-Identifier: Apache-2.0
"""A connector has a name people read and a link to its application (ADR 0292)

`org_connectors.title` and `org_connectors.website_url`: what the organisation's administrator wrote over what
the connector's MCP server announces (`serverInfo.title`, `serverInfo.websiteUrl`). Both are nullable and nothing
is backfilled: without them the console shows the server's own, else the connector's technical name and no link.

Revision ID: c7d1a5e93f28
Revises: a4c8e2f61b57
Create Date: 2026-12-13 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7d1a5e93f28"
down_revision: str | Sequence[str] | None = "a4c8e2f61b57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.add_column(sa.Column("title", sa.String(80), nullable=True))
        batch.add_column(sa.Column("website_url", sa.String(500), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.drop_column("website_url")
        batch.drop_column("title")
