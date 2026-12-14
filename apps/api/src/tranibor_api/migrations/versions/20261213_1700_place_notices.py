# SPDX-License-Identifier: Apache-2.0
"""The outbox of a project's notices: `place_notices` (S94-03, ADR 0294 §8)

One row per destination, unique on (project, event, reference, destination). Forced RLS through the
project, or through the organisation for its own events, which have none.
The downgrade drops the table: the notices not yet delivered are lost.

Revision ID: d2f7a9c40b18
Revises: b7e3c95d1a24
Create Date: 2026-12-13 17:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "d2f7a9c40b18"
down_revision: str | None = "b7e3c95d1a24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "place_notices"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("event", sa.String(length=64), nullable=False),
        sa.Column("reference", sa.String(length=200), nullable=False),
        sa.Column("destination", sa.String(length=64), nullable=False),
        sa.Column("payload", Json(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="queued", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcomes", Json(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_place_notices_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_place_notices_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_place_notices")),
        sa.UniqueConstraint(
            "project_id", "event", "reference", "destination", name="uq_place_notices_once_per_destination"
        ),
    )
    op.create_index(op.f("ix_place_notices_org_id"), TABLE, ["org_id"], unique=False)
    op.create_index(op.f("ix_place_notices_project_id"), TABLE, ["project_id"], unique=False)
    # The organisation's own events have no project: a UNIQUE constraint holds nothing on a NULL.
    op.create_index(
        "uq_place_notices_once_per_org_destination",
        TABLE,
        ["org_id", "event", "reference", "destination"],
        unique=True,
        sqlite_where=sa.text("project_id IS NULL"),
        postgresql_where=sa.text("project_id IS NULL"),
    )
    op.create_index("ix_place_notices_due", TABLE, ["status", "next_attempt_at"])
    if _postgres():
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {TABLE}_org_isolation ON {TABLE}
            USING (
              '*' = ANY(choregos_current_orgs())
              OR choregos_project_org(project_id) = ANY(choregos_current_orgs())
              OR (project_id IS NULL AND choregos_org_slug(org_id) = ANY(choregos_current_orgs()))
            )
            """
        )


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_table(TABLE)
