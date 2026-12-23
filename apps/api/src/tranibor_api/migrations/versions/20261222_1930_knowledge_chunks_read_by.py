# SPDX-License-Identifier: Apache-2.0
"""A chunk of a page OCR read says so (ADR 0354 §4): `knowledge_chunks.read_by`

`NULL` for every existing chunk: none was read by OCR before this revision.

Revision ID: 8c2e4a6f0b13
Revises: 3e7b9d1f5a20
Create Date: 2026-12-22 19:30:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "8c2e4a6f0b13"
down_revision: str | None = "3e7b9d1f5a20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_chunks") as batch:
        batch.add_column(sa.Column("read_by", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("knowledge_chunks") as batch:
        batch.drop_column("read_by")
