# SPDX-License-Identifier: Apache-2.0
"""A declared provider says how it is served and what its account is (S106-05, ADR 0350)

`served_through` is `direct` (today's behaviour) or `gateway`: the deployment's gateway routes the provider's
models. `account` is what the provider said of the account behind the key at its last test (null until read).
Both are additive; every existing provider stays `direct`. The downgrade drops the two columns.

Revision ID: b4d27c9e1a63
Revises: 8b4e1f6a3c97
Create Date: 2026-12-21 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "b4d27c9e1a63"
down_revision: str | None = "8b4e1f6a3c97"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("model_providers") as batch:
        batch.add_column(
            sa.Column("served_through", sa.String(length=16), server_default="direct", nullable=False)
        )
        batch.add_column(sa.Column("account", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("model_providers") as batch:
        batch.drop_column("account")
        batch.drop_column("served_through")
