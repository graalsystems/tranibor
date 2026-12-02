# SPDX-License-Identifier: Apache-2.0
"""A knowledge document's MinHash signature, for near duplicates (S88-06, ADR 0246 §2):
`knowledge_documents.minhash`

Existing documents have none until they are converted again or their base is reindexed; the base's health
report counts them apart.

Revision ID: 5c1f9b7e2d48
Revises: 81e0c428d945
Create Date: 2026-12-01 16:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "5c1f9b7e2d48"
down_revision: str | None = "81e0c428d945"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("knowledge_documents") as batch:
        batch.add_column(sa.Column("minhash", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("knowledge_documents") as batch:
        batch.drop_column("minhash")
