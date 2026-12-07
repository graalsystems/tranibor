# SPDX-License-Identifier: Apache-2.0
"""A binding remembers that an administrator lifted its connector's restriction (S63-89, ADR 0133)

`assistant_tool_bindings.lifts_availability` (boolean, false by default): true when an administrator made or
confirmed the binding while its connector was `selected_projects`. Only such a binding reaches the connector
from the installation's discussions and tasks whatever the projects it is turned on for; any other binding
follows the connector's availability (ADR 0074), so an administrator who restricts a connector later cuts off
every binding an owner made before. Existing rows are false: no binding lifted anything before this column,
and who made them is not known. An administrator re-binds a need to lift it; the readiness says which.

Revision ID: 8e4a2c6f1b97
Revises: 3d5f7a9c1e62
Create Date: 2026-12-06 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8e4a2c6f1b97"
down_revision: str | Sequence[str] | None = "3d5f7a9c1e62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("assistant_tool_bindings") as batch:
        batch.add_column(
            sa.Column("lifts_availability", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("assistant_tool_bindings") as batch:
        batch.drop_column("lifts_availability")
