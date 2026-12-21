# SPDX-License-Identifier: Apache-2.0
"""The organisation's space policy, and connectors reachable from spaces (S105-05, ADR 0348 §6)

`org_space_policies` holds one row per organisation: who may spend in a member's space, the monthly cap per
person and the cap of one run, the network, memory, a personal runner, a lent subscription and the
retentions. An organisation without a row reads the defaults. Under forced RLS on the organisation, as every
organisation's table.

`org_connectors.available_in_spaces` replaces turning a `selected_projects` connector on for a member's
hidden space project: every connector that has a row in `org_connector_projects` for a project of kind
`personal` is made available in spaces, and those rows are deleted (nothing reads them any more). The
downgrade gives each connector available in spaces and restricted to selected projects a row for every
space of its organisation, then drops the column and the table.

Revision ID: 7b3e5d1a9c60
Revises: d97e67b6bcb1
Create Date: 2026-12-21 13:00:00+00:00
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "7b3e5d1a9c60"
down_revision: str | None = "d97e67b6bcb1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "org_space_policies"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("audience_groups", Json(), nullable=False),
        sa.Column("month_cap_usd", sa.Float(), nullable=True),
        sa.Column("run_cap_usd", sa.Float(), nullable=True),
        sa.Column("allow_domains", Json(), nullable=False),
        sa.Column("deny_domains", Json(), nullable=False),
        sa.Column("memory_enabled", sa.Boolean(), nullable=False),
        sa.Column("personal_runner_allowed", sa.Boolean(), nullable=False),
        sa.Column("lent_subscription_allowed", sa.Boolean(), nullable=False),
        sa.Column("run_retention_days", sa.Integer(), nullable=False),
        sa.Column("discussion_retention_days", sa.Integer(), nullable=True),
        sa.Column("frozen_retention_days", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(length=320), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f(f"fk_{TABLE}_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.UniqueConstraint("org_id", name=op.f(f"uq_{TABLE}_org_id")),
    )
    op.create_index(op.f(f"ix_{TABLE}_org_id"), TABLE, ["org_id"], unique=False)
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {TABLE}_org_isolation ON {TABLE}
            USING (
              '*' = ANY(choregos_current_orgs())
              OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())
            )
            """
        )
    with op.batch_alter_table("org_connectors") as batch:
        batch.add_column(
            sa.Column("available_in_spaces", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
    if connection.dialect.name == "postgresql":
        # Forced RLS: the migrating role sees no row without this (S39-27, S40-22e).
        connection.execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))
    connection.execute(
        sa.text(
            "UPDATE org_connectors SET available_in_spaces = true WHERE id IN ("
            "SELECT ocp.connector_id FROM org_connector_projects ocp WHERE ocp.project_id IN ("
            "SELECT p.id FROM projects p WHERE p.kind = 'personal'))"
        )
    )
    connection.execute(
        sa.text(
            "DELETE FROM org_connector_projects WHERE project_id IN "
            "(SELECT p.id FROM projects p WHERE p.kind = 'personal')"
        )
    )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        connection.execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))
    pairs = connection.execute(
        sa.text(
            "SELECT c.org_id, c.id, p.id FROM org_connectors c JOIN projects p ON p.org_id = c.org_id "
            "WHERE c.available_in_spaces AND c.availability = 'selected_projects' AND p.kind = 'personal'"
        )
    ).all()
    for org_id, connector_id, project_id in pairs:
        connection.execute(
            sa.text(
                "INSERT INTO org_connector_projects (id, org_id, connector_id, project_id, created_at, "
                "updated_at) VALUES (:id, :org_id, :connector_id, :project_id, CURRENT_TIMESTAMP, "
                "CURRENT_TIMESTAMP)"
            ),
            {
                "id": str(uuid.uuid4()),
                "org_id": org_id,
                "connector_id": connector_id,
                "project_id": project_id,
            },
        )
    with op.batch_alter_table("org_connectors") as batch:
        batch.drop_column("available_in_spaces")
    if connection.dialect.name == "postgresql":
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index(op.f(f"ix_{TABLE}_org_id"), table_name=TABLE)
    op.drop_table(TABLE)
