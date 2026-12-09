# SPDX-License-Identifier: Apache-2.0
"""An operation's approval may depend on its arguments (S90-16, ADR 0250)

`connector_operations.approval_when`: a JSON Schema a call's arguments are tested against; a call that
matches needs a person, the organisation's rule. `project_operation_policies.approval_when`: what a project
adds. Both null on every existing row: no call needs a person that did not. The downgrade drops both.

Revision ID: 3b5d7f9a1c24
Revises: 9e4b6d8f0a21
Create Date: 2026-12-09 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "3b5d7f9a1c24"
down_revision: str | None = "9e4b6d8f0a21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("connector_operations") as table:
        table.add_column(sa.Column("approval_when", Json(), nullable=True))
    with op.batch_alter_table("project_operation_policies") as table:
        table.add_column(sa.Column("approval_when", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("project_operation_policies") as table:
        table.drop_column("approval_when")
    with op.batch_alter_table("connector_operations") as table:
        table.drop_column("approval_when")
