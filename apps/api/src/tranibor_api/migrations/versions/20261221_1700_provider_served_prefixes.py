# SPDX-License-Identifier: Apache-2.0
"""A gateway-served provider says which of its route prefixes the gateway lists (S106-21, ADR 0350)

`served_prefixes` is the list of the provider kind's route prefixes (`openrouter`, `openrouter-zdr`) that the
deployment's gateway listed at the provider's last test or refresh; null until read (a provider served before
this column existed: only its first prefix is then taken as served). A catalogue entry under a prefix that is
not listed is refused as unusable. Additive; the downgrade drops the column.

Revision ID: d5a81f3c9e27
Revises: c7e2a95d4b18
Create Date: 2026-12-21 17:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "d5a81f3c9e27"
down_revision: str | None = "c7e2a95d4b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("model_providers") as batch:
        batch.add_column(sa.Column("served_prefixes", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("model_providers") as batch:
        batch.drop_column("served_prefixes")
