# SPDX-License-Identifier: Apache-2.0
"""Where a project's memory lives: `projects.memory_tenant` (S112-03)

A project slug is unique only within an organisation, and the memory tenant was the bare slug. A project
made from now on gets `<organisation id>.<slug>`; every existing one keeps its slug, so no memory moves.
Two projects that already shared a tenant still do: nobody can tell whose memory is whose. The API logs
`memory.tenant_shared` for them at start-up. The downgrade drops the column.

The column stays nullable: the previous release still serves while this runs, and makes projects without it.
Such a project is read as one made from now on (`Project.own_memory_tenant`).

Revision ID: b5e2c8a4f190
Revises: b41d7c09e6a2
Create Date: 2026-12-28 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b5e2c8a4f190"
down_revision: str | None = "b41d7c09e6a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("memory_tenant", sa.String(length=200), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        # Forced row-level security: without a scope the update would see no row.
        op.execute("SELECT set_config('app.current_orgs', '*', true)")
    op.execute("UPDATE projects SET memory_tenant = slug")


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("memory_tenant")
