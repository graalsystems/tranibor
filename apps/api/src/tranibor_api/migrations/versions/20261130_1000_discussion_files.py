# SPDX-License-Identifier: Apache-2.0
"""Discussion files: `knowledge_bases.kind` and `conversation_sources` (S63-69, ADR 0237)

A person's files in a discussion live in ONE private base of the kind `personal`, created on the first upload.
Every existing base is `standard`. On PostgreSQL a RESTRICTIVE policy hides a personal base (and its documents
and chunks) from everyone but the platform scope and its owner: the base resolves its owner through its
`owner_project`, the person's personal space, which row-level security already reads for its owner alone. An
organisation administrator therefore gets nothing, whatever the application layer says.

`conversation_sources` links a discussion to the documents it was given; it follows its conversation's own
policy (a conversation is read by its opener alone). The downgrade deletes every personal base (with its
documents and chunks) and drops the table: the files are lost.

Revision ID: 7d2b9e4a1c6f
Revises: 7d2b5e9a1c34
Create Date: 2026-11-30 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7d2b9e4a1c6f"
down_revision: str | None = "7d2b5e9a1c34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "conversation_sources"
PLATFORM = "'*' = ANY(choregos_current_orgs())"

POLICIES = {
    "knowledge_bases": (
        "knowledge_bases_personal",
        f"""
        {PLATFORM}
        OR kind <> 'personal'
        OR EXISTS (
          SELECT 1 FROM projects p
          WHERE p.org_id = knowledge_bases.org_id AND p.slug = knowledge_bases.owner_project
        )
        """,
    ),
    "knowledge_documents": (
        "knowledge_documents_personal",
        f"""
        {PLATFORM}
        OR EXISTS (SELECT 1 FROM knowledge_bases b WHERE b.id = knowledge_documents.knowledge_base_id)
        """,
    ),
    "knowledge_chunks": (
        "knowledge_chunks_personal",
        f"""
        {PLATFORM}
        OR EXISTS (SELECT 1 FROM knowledge_bases b WHERE b.id = knowledge_chunks.knowledge_base_id)
        """,
    ),
    TABLE: (
        f"{TABLE}_owner",
        f"""
        {PLATFORM}
        OR EXISTS (SELECT 1 FROM agent_sessions s WHERE s.id = {TABLE}.conversation_id)
        """,
    ),
}


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.add_column(sa.Column("kind", sa.String(length=16), server_default="standard", nullable=False))
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_conversation_sources_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["agent_sessions.id"],
            name=op.f("fk_conversation_sources_conversation_id_agent_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["knowledge_documents.id"],
            name=op.f("fk_conversation_sources_document_id_knowledge_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversation_sources")),
        sa.UniqueConstraint("conversation_id", "document_id", name="uq_conversation_sources_doc"),
    )
    for column in ("org_id", "conversation_id", "document_id"):
        op.create_index(op.f(f"ix_conversation_sources_{column}"), TABLE, [column], unique=False)
    if _postgres():
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {TABLE}_org_isolation ON {TABLE}
            USING ({PLATFORM} OR choregos_org_slug(org_id) = ANY(choregos_current_orgs()))
            """
        )
        for table, (name, using) in POLICIES.items():
            op.execute(f"CREATE POLICY {name} ON {table} AS RESTRICTIVE USING ({using})")


def downgrade() -> None:
    if _postgres():
        for table, (name, _) in POLICIES.items():
            op.execute(f"DROP POLICY IF EXISTS {name} ON {table}")
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
        op.execute("SELECT set_config('app.current_orgs', '*', true)")
    op.execute("DELETE FROM knowledge_bases WHERE kind = 'personal'")
    for column in ("document_id", "conversation_id", "org_id"):
        op.drop_index(op.f(f"ix_conversation_sources_{column}"), table_name=TABLE)
    op.drop_table(TABLE)
    with op.batch_alter_table("knowledge_bases") as batch:
        batch.drop_column("kind")
