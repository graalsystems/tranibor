# SPDX-License-Identifier: Apache-2.0
"""The conversation suites of an upgraded agent are played after the upgrade commits (S63-165, ADR 0355)

`agent_suite_checks`: a revision a plugin upgrade published whose move to production waits for its
conversation suites, played after the upgrade's transaction and its organisation's lock; kept with its verdict
(`moved`, `held`, `superseded`) once applied, so that a check a crash left `pending` is resumed at start-up.
An organisation table under forced row-level security like every other (ADR 0026). Additive; the downgrade
drops it, and a pending check with it (its revision stays saved, production where it was).

Revision ID: 7b2e9c4d1a63
Revises: 8c2e4a6f0b13
Create Date: 2026-12-23 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b2e9c4d1a63"
down_revision: str | None = "8c2e4a6f0b13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "agent_suite_checks"
PLATFORM = "'*' = ANY(choregos_current_orgs())"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("agent_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("previous_version", sa.Integer(), nullable=True),
        sa.Column("requested_by", sa.String(length=200), nullable=True),
        sa.Column("plugin", sa.String(length=200), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("claim", sa.String(length=36), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "state IN ('pending', 'moved', 'held', 'superseded')", name=op.f("ck_agent_suite_checks_state")
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_agent_suite_checks_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name=op.f("fk_agent_suite_checks_agent_id_agents"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_suite_checks")),
        sa.UniqueConstraint("agent_id", "version", name="uq_agent_suite_checks_agent_version"),
    )  # fmt: skip
    for column in ("org_id", "agent_id", "state"):
        op.create_index(op.f(f"ix_{TABLE}_{column}"), TABLE, [column], unique=False)
    if _postgres():
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {TABLE}_org_isolation ON {TABLE}
            USING ({PLATFORM} OR choregos_org_slug(org_id) = ANY(choregos_current_orgs()))
            """
        )


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    for column in ("state", "agent_id", "org_id"):
        op.drop_index(op.f(f"ix_{TABLE}_{column}"), table_name=TABLE)
    op.drop_table(TABLE)
