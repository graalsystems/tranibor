# SPDX-License-Identifier: Apache-2.0
"""A built-in knowledge base has a search language (S93-04, ADR 0291)

`knowledge_bases.language` (`simple` by default: words as written, which is what every base did until now). On
PostgreSQL the chunks also get `search_tsv_lang`, a `tsvector` filled at indexing with the base's text-search
configuration, and its GIN index; it stays empty for a `simple` base, so nothing changes for an existing one. The
column is not generated: the configuration is the base's, not the table's. SQLite has neither the column nor the
index (it has no text-search configurations). The downgrade drops the column and the index on PostgreSQL and the
base's language everywhere: a base then searches as `simple` again.

Revision ID: a4c8e2f61b57
Revises: 9d2f6b8a4c13
Create Date: 2026-12-12 11:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4c8e2f61b57"
down_revision: str | Sequence[str] | None = "9d2f6b8a4c13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "knowledge_chunks"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.add_column(sa.Column("language", sa.String(16), server_default="simple", nullable=False))
    if _postgres():
        op.execute(f"ALTER TABLE {TABLE} ADD COLUMN search_tsv_lang tsvector")
        op.execute(f"CREATE INDEX ix_{TABLE}_search_tsv_lang ON {TABLE} USING gin (search_tsv_lang)")


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP INDEX IF EXISTS ix_{TABLE}_search_tsv_lang")
        op.execute(f"ALTER TABLE {TABLE} DROP COLUMN IF EXISTS search_tsv_lang")
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.drop_column("language")
