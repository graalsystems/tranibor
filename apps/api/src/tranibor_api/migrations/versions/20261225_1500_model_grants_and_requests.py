# SPDX-License-Identifier: Apache-2.0
"""A model granted to projects and asked for: `model_requests`, `model_catalogue_grants` (S106-40, ADR 0384)

A grant names a catalogue entry and a project that may use it while it is not enabled for the organisation. A
request names the entry, the project, who asks and why, its state (`pending`, `approved`, `refused`,
`withdrawn`), who decided it, when, why and for whom. One pending request per entry and project, kept by a
partial unique index. Both tables go with their entry, their project and their organisation, and are under
forced RLS on the organisation. No row exists before this revision, so nothing changes at the upgrade; the
downgrade drops the two tables and the grants and requests with them.

Revision ID: b6d3f8a1c472
Revises: 9a4c7e2d5b18
Create Date: 2026-12-25 15:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b6d3f8a1c472"
down_revision: str | None = "9a4c7e2d5b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REQUESTS = "model_requests"
GRANTS = "model_catalogue_grants"
PENDING = "uq_model_requests_pending"


def _fk(table: str, column: str, target: str, ondelete: str = "CASCADE") -> sa.ForeignKeyConstraint:
    referred, _, _ = target.partition(".")
    return sa.ForeignKeyConstraint(
        [column], [target], name=op.f(f"fk_{table}_{column}_{referred}"), ondelete=ondelete
    )


def _timestamp(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _isolate(table: str) -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY {table}_org_isolation ON {table}
        USING (
          '*' = ANY(choregos_current_orgs())
          OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())
        )
        """
    )


def upgrade() -> None:
    op.create_table(
        REQUESTS,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("entry_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("requested_by", sa.String(length=320), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("data_warning", sa.Text(), nullable=True),
        sa.Column("decided_by", sa.String(length=320), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.String(length=500), nullable=True),
        sa.Column("decision_scope", sa.String(length=16), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'refused', 'withdrawn')", name=op.f(f"ck_{REQUESTS}_status")
        ),
        sa.CheckConstraint(
            "decision_scope IN ('project', 'organisation')", name=op.f(f"ck_{REQUESTS}_decision_scope")
        ),
        _fk(REQUESTS, "org_id", "organizations.id"),
        _fk(REQUESTS, "entry_id", "model_catalogue.id"),
        _fk(REQUESTS, "project_id", "projects.id"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{REQUESTS}")),
    )
    op.create_index(f"ix_{REQUESTS}_org_id_status", REQUESTS, ["org_id", "status"], unique=False)
    for column in ("entry_id", "project_id"):
        op.create_index(op.f(f"ix_{REQUESTS}_{column}"), REQUESTS, [column], unique=False)
    op.create_index(
        PENDING,
        REQUESTS,
        ["entry_id", "project_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )
    _isolate(REQUESTS)

    op.create_table(
        GRANTS,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("entry_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("granted_by", sa.String(length=320), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_id", sa.String(length=36), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        _fk(GRANTS, "org_id", "organizations.id"),
        _fk(GRANTS, "entry_id", "model_catalogue.id"),
        _fk(GRANTS, "project_id", "projects.id"),
        _fk(GRANTS, "request_id", f"{REQUESTS}.id", "SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{GRANTS}")),
        sa.UniqueConstraint("entry_id", "project_id", name=f"uq_{GRANTS}_entry_project"),
    )
    for column in ("org_id", "entry_id", "project_id"):
        op.create_index(op.f(f"ix_{GRANTS}_{column}"), GRANTS, [column], unique=False)
    _isolate(GRANTS)


def downgrade() -> None:
    postgres = op.get_bind().dialect.name == "postgresql"
    if postgres:
        op.execute(f"DROP POLICY IF EXISTS {GRANTS}_org_isolation ON {GRANTS}")
    for column in ("project_id", "entry_id", "org_id"):
        op.drop_index(op.f(f"ix_{GRANTS}_{column}"), table_name=GRANTS)
    op.drop_table(GRANTS)
    if postgres:
        op.execute(f"DROP POLICY IF EXISTS {REQUESTS}_org_isolation ON {REQUESTS}")
    op.drop_index(PENDING, table_name=REQUESTS)
    for column in ("project_id", "entry_id"):
        op.drop_index(op.f(f"ix_{REQUESTS}_{column}"), table_name=REQUESTS)
    op.drop_index(f"ix_{REQUESTS}_org_id_status", table_name=REQUESTS)
    op.drop_table(REQUESTS)
