# SPDX-License-Identifier: Apache-2.0
"""OCR of a knowledge base's pages without text (ADR 0354): `knowledge_bases.ocr`, `knowledge_documents.ocr`,
`knowledge_ocr_pages`

The base's setting is a JSON column, `NULL` (off) for every existing base; a document's is what OCR did for
it, `NULL` until a PDF with pages without text is converted. The pages OCR read are an
organisation table under forced row-level security like every other (ADR 0026), and restricted like a base's
chunks: the text read from a page of a personal base (ADR 0237) is visible only where its base is.

Revision ID: 3e7b9d1f5a20
Revises: d5a81f3c9e27
Create Date: 2026-12-22 19:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "3e7b9d1f5a20"
down_revision: str | None = "d5a81f3c9e27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "knowledge_ocr_pages"
PLATFORM = "'*' = ANY(choregos_current_orgs())"
#: The organisations of the session, by id: read once per statement, not once per row (as the chunks).
PER_ID = "org_id = ANY(ARRAY(SELECT o.id FROM organizations o WHERE o.slug = ANY(choregos_current_orgs())))"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    for table in ("knowledge_bases", "knowledge_documents"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("ocr", Json(), nullable=True))
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("knowledge_base_id", sa.String(length=36), nullable=False),
        sa.Column("digest", sa.String(length=80), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("model_version", sa.String(length=64), nullable=False),
        sa.Column("settings_digest", sa.String(length=64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f("fk_knowledge_ocr_pages_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"], ["knowledge_bases.id"],
            name=op.f("fk_knowledge_ocr_pages_knowledge_base_id_knowledge_bases"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_ocr_pages")),
        sa.UniqueConstraint(
            "knowledge_base_id", "digest", "page", "model", "model_version", "settings_digest",
            name="uq_knowledge_ocr_pages_reading",
        ),
    )  # fmt: skip
    for column in ("org_id", "knowledge_base_id"):
        op.create_index(op.f(f"ix_{TABLE}_{column}"), TABLE, [column], unique=False)
    if _postgres():
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {TABLE}_org_isolation ON {TABLE} USING ({PLATFORM} OR {PER_ID})")
        op.execute(
            f"""
            CREATE POLICY {TABLE}_personal ON {TABLE} AS RESTRICTIVE USING (
              {PLATFORM}
              OR EXISTS (SELECT 1 FROM knowledge_bases b WHERE b.id = {TABLE}.knowledge_base_id)
            )
            """  # noqa: S608 - constants
        )


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_personal ON {TABLE}")
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    for column in ("knowledge_base_id", "org_id"):
        op.drop_index(op.f(f"ix_{TABLE}_{column}"), table_name=TABLE)
    op.drop_table(TABLE)
    for table in ("knowledge_documents", "knowledge_bases"):
        with op.batch_alter_table(table) as batch:
            batch.drop_column("ocr")
