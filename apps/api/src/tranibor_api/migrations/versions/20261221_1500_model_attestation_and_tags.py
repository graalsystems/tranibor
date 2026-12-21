# SPDX-License-Identifier: Apache-2.0
"""An administrator attests what a model does with data, and tags it (S106-07, ADR 0350, ADR 0351)

`model_catalogue.tags` (the administrator's labels, a data policy may name them) and
`model_catalogue.data_handling_override` (what the administrator attests, key by key; null: nothing).
Both are additive; every existing row has no tag and no attestation. The downgrade drops the two columns.

Revision ID: c7e2a95d4b18
Revises: b4d27c9e1a63
Create Date: 2026-12-21 15:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "c7e2a95d4b18"
down_revision: str | None = "b4d27c9e1a63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("model_catalogue") as batch:
        batch.add_column(sa.Column("tags", Json(), server_default="[]", nullable=False))
        batch.add_column(sa.Column("data_handling_override", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("model_catalogue") as batch:
        batch.drop_column("data_handling_override")
        batch.drop_column("tags")
