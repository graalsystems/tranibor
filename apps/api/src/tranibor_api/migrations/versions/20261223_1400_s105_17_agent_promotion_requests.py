# SPDX-License-Identifier: Apache-2.0
"""The promotion the owner of a personal agent asks for: `agent_promotion_requests` (S105-17, ADR 0348 §13)

A request names the agent, who asked, where to (the organisation, or a project), the version asked for, what the
owner says of it, its state (`pending`, `accepted`, `refused`, `withdrawn`), who decided it, when, and why it was
refused. One pending request per agent, kept by a partial unique index. Under forced RLS on the organisation, as
every organisation's table: the service decides who reads a row (the agent's owner, and whoever decides the
promotion). No row exists before this revision; the downgrade drops the table and the requests with it.

Revision ID: 8d1f4b6a2c93
Revises: 5f2c8e1d7a40
Create Date: 2026-12-23 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8d1f4b6a2c93"
down_revision: str | None = "5f2c8e1d7a40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "agent_promotion_requests"
PENDING = "uq_agent_promotion_requests_pending"


def _fk(column: str, target: str, ondelete: str) -> sa.ForeignKeyConstraint:
    table, _, _ = target.partition(".")
    return sa.ForeignKeyConstraint(
        [column], [target], name=op.f(f"fk_{TABLE}_{column}_{table}"), ondelete=ondelete
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("agent_id", sa.String(length=36), nullable=False),
        sa.Column("asked_by", sa.String(length=36), nullable=True),
        sa.Column("target_scope", sa.String(length=16), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("decided_by", sa.String(length=36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("target_scope IN ('org', 'project')", name=op.f(f"ck_{TABLE}_target_scope")),
        sa.CheckConstraint(
            "(target_scope = 'project') = (project_id IS NOT NULL)", name=op.f(f"ck_{TABLE}_target_project")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'refused', 'withdrawn')", name=op.f(f"ck_{TABLE}_status")
        ),
        _fk("org_id", "organizations.id", "CASCADE"),
        _fk("agent_id", "agents.id", "CASCADE"),
        _fk("asked_by", "users.id", "SET NULL"),
        _fk("project_id", "projects.id", "CASCADE"),
        _fk("decided_by", "users.id", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    for column in ("org_id", "agent_id", "project_id"):
        op.create_index(op.f(f"ix_{TABLE}_{column}"), TABLE, [column], unique=False)
    op.create_index(
        PENDING,
        TABLE,
        ["agent_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )
    if op.get_bind().dialect.name == "postgresql":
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


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index(PENDING, table_name=TABLE)
    for column in ("project_id", "agent_id", "org_id"):
        op.drop_index(op.f(f"ix_{TABLE}_{column}"), table_name=TABLE)
    op.drop_table(TABLE)
