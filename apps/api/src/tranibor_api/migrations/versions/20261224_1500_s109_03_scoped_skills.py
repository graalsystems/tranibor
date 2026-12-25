# SPDX-License-Identifier: Apache-2.0
"""The skills of a project and of a person: `scoped_skills`, their versions, what is asked to be shared (S109-03, ADR 0362)

Apart from `skills`, so that nothing that finds a skill by organisation and slug for an agent or a run can find
one of these. Under forced RLS on the organisation, as every organisation's table: the service decides who reads a
row (its owner alone for a personal skill). No row exists before this revision; the downgrade drops the three tables
and the skills with them.

Revision ID: 4c7e2a9d5b18
Revises: 2d9f5b7e1a83
Create Date: 2026-12-24 15:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4c7e2a9d5b18"
down_revision: str | None = "2d9f5b7e1a83"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SKILLS = "scoped_skills"
VERSIONS = "scoped_skill_versions"
REQUESTS = "skill_share_requests"
PENDING = "uq_skill_share_requests_pending"
INDEXES = {
    SKILLS: ("org_id", "project_id", "owner_id"),
    VERSIONS: ("skill_id", "org_id"),
    REQUESTS: ("org_id", "skill_id", "project_id"),
}


def _fk(table: str, column: str, target: str, ondelete: str) -> sa.ForeignKeyConstraint:
    other, _, _ = target.partition(".")
    return sa.ForeignKeyConstraint(
        [column], [target], name=op.f(f"fk_{table}_{column}_{other}"), ondelete=ondelete
    )


def _own(table: str) -> list[sa.schema.SchemaItem]:
    return [
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
        _fk(table, "org_id", "organizations.id", "CASCADE"),
    ]


def upgrade() -> None:
    op.create_table(
        SKILLS,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("owner_id", sa.String(length=36), nullable=True),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("owner_left_at", sa.DateTime(timezone=True), nullable=True),
        *_own(SKILLS),
        _fk(SKILLS, "project_id", "projects.id", "CASCADE"),
        _fk(SKILLS, "owner_id", "users.id", "CASCADE"),
        sa.CheckConstraint("scope IN ('personal', 'project')", name=op.f(f"ck_{SKILLS}_scope")),
        sa.CheckConstraint(
            "(scope = 'project') = (project_id IS NOT NULL)", name=op.f(f"ck_{SKILLS}_scope_project")
        ),
        sa.CheckConstraint(
            "(scope = 'personal') = (owner_id IS NOT NULL)", name=op.f(f"ck_{SKILLS}_scope_owner")
        ),
        sa.CheckConstraint("status IN ('active', 'archived')", name=op.f(f"ck_{SKILLS}_status")),
        sa.UniqueConstraint("project_id", "slug", name="uq_scoped_skills_project_slug"),
        sa.UniqueConstraint("org_id", "owner_id", "slug", name="uq_scoped_skills_owner_slug"),
    )
    op.create_table(
        VERSIONS,
        sa.Column("skill_id", sa.String(length=36), nullable=False),
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("digest", sa.String(length=80), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("risk", sa.String(length=8), nullable=False),
        sa.Column("findings", sa.JSON(), nullable=True),
        *_own(VERSIONS),
        _fk(VERSIONS, "skill_id", f"{SKILLS}.id", "CASCADE"),
        _fk(VERSIONS, "created_by", "users.id", "SET NULL"),
        sa.CheckConstraint("risk IN ('low', 'medium')", name=op.f(f"ck_{VERSIONS}_risk")),
        sa.UniqueConstraint("skill_id", "version", name="uq_scoped_skill_versions_skill_version"),
    )
    op.create_table(
        REQUESTS,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("skill_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("target_scope", sa.String(length=16), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("asked_by", sa.String(length=36), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("decided_by", sa.String(length=36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        *_own(REQUESTS),
        _fk(REQUESTS, "skill_id", f"{SKILLS}.id", "CASCADE"),
        _fk(REQUESTS, "project_id", "projects.id", "CASCADE"),
        _fk(REQUESTS, "asked_by", "users.id", "SET NULL"),
        _fk(REQUESTS, "decided_by", "users.id", "SET NULL"),
        sa.CheckConstraint("target_scope IN ('org', 'project')", name=op.f(f"ck_{REQUESTS}_target_scope")),
        sa.CheckConstraint(
            "(target_scope = 'project') = (project_id IS NOT NULL)",
            name=op.f(f"ck_{REQUESTS}_target_project"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'refused', 'withdrawn')", name=op.f(f"ck_{REQUESTS}_status")
        ),
    )
    for table, columns in INDEXES.items():
        for column in columns:
            op.create_index(op.f(f"ix_{table}_{column}"), table, [column], unique=False)
    op.create_index(
        PENDING,
        REQUESTS,
        ["skill_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )
    if op.get_bind().dialect.name == "postgresql":
        for table in INDEXES:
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


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for table in INDEXES:
            op.execute(f"DROP POLICY IF EXISTS {table}_org_isolation ON {table}")
    op.drop_index(PENDING, table_name=REQUESTS)
    for table in (REQUESTS, VERSIONS, SKILLS):
        for column in reversed(INDEXES[table]):
            op.drop_index(op.f(f"ix_{table}_{column}"), table_name=table)
        op.drop_table(table)
