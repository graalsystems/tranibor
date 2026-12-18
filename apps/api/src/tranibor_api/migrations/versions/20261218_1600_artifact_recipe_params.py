# SPDX-License-Identifier: Apache-2.0
"""A recipe's parameter values are its owner's and live beside it: `artifact_heads.recipe_params` (S102-05,
ADR 0334 §5)

The values the next run of the artifact's recipe takes, set by its owner through `PUT
/artifacts/{id}/recipe/params` with no model and without touching the script or its digest, kept as
`{script_digest, params}`: they hold while the recipe's script is that one, and a make that writes a new
script runs with its own values (`tranibor_core.make.Recipe.params`). Null on every existing row. A revision never changes (ADR 0049): what one ran with stays in its
recipe.

Revision ID: 4f2c8a91d6e3
Revises: 3c6f1d8a2e47
Create Date: 2026-12-18 16:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "4f2c8a91d6e3"
down_revision: str | None = "3c6f1d8a2e47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("artifact_heads") as batch:
        batch.add_column(sa.Column("recipe_params", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("artifact_heads") as batch:
        batch.drop_column("recipe_params")
