# SPDX-License-Identifier: Apache-2.0
"""An installed assistant's need narrows the operations it calls on its connector (OR-1210, ADR 0281)

`assistant_tool_bindings.disabled_operations`: a JSON list of the manifest's operations of the need that those
who manage the installation switched off for it. A column with a server default `[]` on an existing table:
every binding keeps calling what its connector's rule allows, so nothing changes until a list is filled. The
downgrade drops it, and with it what each installation had switched off: every installation then calls what
the connector's rule allows again, as before. `assistant_tool_bindings` is already under forced row-level
security, so no policy is added.

Revision ID: 8c3e5a7d1f92
Revises: 7a41c9e2d5b8
Create Date: 2026-12-10 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "8c3e5a7d1f92"
down_revision: str | Sequence[str] | None = "7a41c9e2d5b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("assistant_tool_bindings") as batch:
        batch.add_column(sa.Column("disabled_operations", Json(), server_default="[]", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("assistant_tool_bindings") as batch:
        batch.drop_column("disabled_operations")
