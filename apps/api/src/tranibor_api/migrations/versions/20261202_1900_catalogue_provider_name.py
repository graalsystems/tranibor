# SPDX-License-Identifier: Apache-2.0
"""The model catalogue names the provider that serves a model (ADR 0258 §5): `model_catalogue.provider_name`

Nullable: an entry that names none runs through the organisation's gateway as before.

Revision ID: 9b4e6d2a8c15
Revises: 8a4f2c6d1e97
Create Date: 2026-12-02 19:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9b4e6d2a8c15"
down_revision: str | None = "8a4f2c6d1e97"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("model_catalogue", sa.Column("provider_name", sa.String(40), nullable=True))
    op.create_index("ix_model_catalogue_provider_name", "model_catalogue", ["provider_name"])


def downgrade() -> None:
    op.drop_index("ix_model_catalogue_provider_name", table_name="model_catalogue")
    op.drop_column("model_catalogue", "provider_name")
