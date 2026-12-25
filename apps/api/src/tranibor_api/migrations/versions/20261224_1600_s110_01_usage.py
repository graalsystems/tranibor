# SPDX-License-Identifier: Apache-2.0
"""An organisation's usage, month by month: `usage_activity` and `usage_months` (S110-01, ADR 0383)

`usage_activity` has one row per organisation, UTC month, person and door; `usage_months` one row per organisation
and month that was recorded, with the frozen figures once it is closed. Both under forced RLS on the organisation,
as every organisation's table: the routes decide who reads them (an administrator), and answer counts only.

Two new, empty tables: no existing row is read or rewritten. Adding their foreign keys takes a `SHARE ROW EXCLUSIVE`
lock on `organizations` and `users`, which stops their writes for the time of a catalogue change; `lock_timeout`
bounds how long it waits for it. The downgrade drops both tables, and the history they hold with them.

Revision ID: 3b7e5d90c1f4
Revises: 9a4c7e2d5b18
Create Date: 2026-12-24 16:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3b7e5d90c1f4"
down_revision: str | None = "9a4c7e2d5b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVITY = "usage_activity"
MONTHS = "usage_months"
JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _fk(table: str, column: str, target: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column], [f"{target}.id"], name=op.f(f"fk_{table}_{column}_{target}"), ondelete="CASCADE"
    )


def upgrade() -> None:
    on_postgresql = op.get_bind().dialect.name == "postgresql"
    waits = op.get_bind().scalar(sa.text("SHOW lock_timeout")) if on_postgresql else ""
    if on_postgresql:
        op.execute("SET LOCAL lock_timeout = '10s'")
    op.create_table(
        ACTIVITY,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("door", sa.String(length=16), nullable=False),
        sa.Column("first_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actions", sa.Integer(), nullable=False),
        _fk(ACTIVITY, "org_id", "organizations"),
        _fk(ACTIVITY, "user_id", "users"),
        sa.PrimaryKeyConstraint("org_id", "month", "user_id", "door", name=op.f(f"pk_{ACTIVITY}")),
    )
    op.create_index(op.f(f"ix_{ACTIVITY}_user_id"), ACTIVITY, ["user_id"], unique=False)
    op.create_table(
        MONTHS,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("recorded_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("figures", JSON, nullable=True),
        _fk(MONTHS, "org_id", "organizations"),
        sa.PrimaryKeyConstraint("org_id", "month", name=op.f(f"pk_{MONTHS}")),
    )
    if on_postgresql:
        for table in (ACTIVITY, MONTHS):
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
        # The revisions after this one run in the same transaction: they keep the wait they had.
        op.execute(f"SET LOCAL lock_timeout = '{waits}'")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for table in (MONTHS, ACTIVITY):
            op.execute(f"DROP POLICY IF EXISTS {table}_org_isolation ON {table}")
    op.drop_table(MONTHS)
    op.drop_index(op.f(f"ix_{ACTIVITY}_user_id"), table_name=ACTIVITY)
    op.drop_table(ACTIVITY)
