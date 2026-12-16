# SPDX-License-Identifier: Apache-2.0
"""A knowledge base can be a window on an external index (S93-03, ADR 0291)

`knowledge_bases.index_backend` (`builtin` | `external`, default `builtin`), `index_connector` (the name of the
organisation's `knowledge-index` connector) and `index_config` (the index's project, the sources and containers
to narrow to, the principal everyone holds). Three columns on an existing table: every base keeps its built-in
index, so nothing changes until an administrator makes an `external` one. The downgrade drops them, and with
them what each external base said about its index: such a base then reads as a built-in base with no document.
`knowledge_bases` is already under row-level security, so no policy is added.

Revision ID: 9d2f6b8a4c13
Revises: 8c3e5a7d1f92
Create Date: 2026-12-12 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "9d2f6b8a4c13"
down_revision: str | Sequence[str] | None = "8c3e5a7d1f92"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.add_column(sa.Column("index_backend", sa.String(16), server_default="builtin", nullable=False))
        batch.add_column(sa.Column("index_connector", sa.String(64), nullable=True))
        batch.add_column(sa.Column("index_config", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.drop_column("index_config")
        batch.drop_column("index_connector")
        batch.drop_column("index_backend")
