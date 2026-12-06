# SPDX-License-Identifier: Apache-2.0
"""The register of a knowledge base's conflicts (S88-08, ADR 0246 §7): `knowledge_conflicts`

An organisation table under forced row-level security like every other (ADR 0026), and restricted like a
base's chunks: a conflict of a personal base (ADR 0237) is visible only where its base is.

Revision ID: 9d4a6e2b1f70
Revises: 5c1f9b7e2d48
Create Date: 2026-12-01 17:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9d4a6e2b1f70"
down_revision: str | None = "5c1f9b7e2d48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "knowledge_conflicts"
PLATFORM = "'*' = ANY(choregos_current_orgs())"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("knowledge_base_id", sa.String(length=36), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("document_a_id", sa.String(length=36), nullable=True),
        sa.Column("document_b_id", sa.String(length=36), nullable=True),
        sa.Column("filename_a", sa.String(length=255), nullable=False),
        sa.Column("filename_b", sa.String(length=255), nullable=False),
        sa.Column("section_a", sa.String(length=500), nullable=False),
        sa.Column("section_b", sa.String(length=500), nullable=False),
        sa.Column("quote_a", sa.Text(), nullable=False),
        sa.Column("quote_b", sa.Text(), nullable=False),
        sa.Column("verdict", sa.String(length=16), nullable=False),
        sa.Column("subject", sa.String(length=300), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("decided_by", sa.String(length=320), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "state IN ('open', 'dismissed', 'accepted', 'resolved')", name=op.f("ck_knowledge_conflicts_state")
        ),
        sa.CheckConstraint(
            "verdict IN ('contradiction', 'outdated')", name=op.f("ck_knowledge_conflicts_verdict")
        ),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_knowledge_conflicts_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"], ["knowledge_bases.id"],
            name=op.f("fk_knowledge_conflicts_knowledge_base_id_knowledge_bases"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_a_id"], ["knowledge_documents.id"],
            name=op.f("fk_knowledge_conflicts_document_a_id_knowledge_documents"), ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["document_b_id"], ["knowledge_documents.id"],
            name=op.f("fk_knowledge_conflicts_document_b_id_knowledge_documents"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_conflicts")),
        sa.UniqueConstraint("knowledge_base_id", "key", name="uq_knowledge_conflicts_key"),
    )  # fmt: skip
    for column in ("org_id", "knowledge_base_id", "document_a_id", "document_b_id", "state"):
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
        op.execute(
            f"""
            CREATE POLICY {TABLE}_personal ON {TABLE} AS RESTRICTIVE USING (
              {PLATFORM}
              OR EXISTS (SELECT 1 FROM knowledge_bases b WHERE b.id = {TABLE}.knowledge_base_id)
            )
            """
        )


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_personal ON {TABLE}")
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    for column in ("state", "document_b_id", "document_a_id", "knowledge_base_id", "org_id"):
        op.drop_index(op.f(f"ix_{TABLE}_{column}"), table_name=TABLE)
    op.drop_table(TABLE)
