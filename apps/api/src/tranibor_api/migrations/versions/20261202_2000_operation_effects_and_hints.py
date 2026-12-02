# SPDX-License-Identifier: Apache-2.0
"""An operation's access and effects are the organisation's; what the server hints is kept apart (S90-14, ADR 0253)

- `connector_operations.effects`: what a write does beyond `access` (`destructive`, `external`,
  `exports_data`). Null on every existing row, read as none.
- `connector_operations.hinted_access` and `hinted_effects`: what the server's annotations said at the last
  discovery (`readOnlyHint`, `destructiveHint`, `openWorldHint`). Null on every existing row: the next
  discovery fills them, and until then `access` stands for the hint, as it always did.
- `connector_operations.access_set_by_person`: a person set `access` and `effects`; a later discovery never
  overwrites them. False on every existing row: nobody could set them before this revision.

The downgrade drops the four columns; an access a person set stays in `access`, and the earlier code's
next drift would overwrite it from the server's hint again, as it did.

Revision ID: 7c2e4a6b8d10
Revises: 3d7f1a9c5e28
Create Date: 2026-12-02 20:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "7c2e4a6b8d10"
down_revision: str | None = "3d7f1a9c5e28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("connector_operations") as table:
        table.add_column(sa.Column("effects", Json(), nullable=True))
        table.add_column(sa.Column("hinted_access", sa.String(8), nullable=True))
        table.add_column(sa.Column("hinted_effects", Json(), nullable=True))
        table.add_column(
            sa.Column("access_set_by_person", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("connector_operations") as table:
        table.drop_column("access_set_by_person")
        table.drop_column("hinted_effects")
        table.drop_column("hinted_access")
        table.drop_column("effects")
