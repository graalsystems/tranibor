# SPDX-License-Identifier: Apache-2.0
"""The owner's first opening of each revision of a page with records: `artifact_page_openings` (S97-09e, ADR 0314
§6)

One row per revision whose owner opened it as a page: the organisation, the head, the revision (unique) and when.
Until the row exists, no other reader's page gets a channel to the artifact's records. A row goes with its revision
and its head (foreign keys); it is never changed.

On PostgreSQL, the organisation's isolation as every table has it, and restrictive policies: a row is SELECTed by
the platform scope and by a session that reads its head (the head's own policies); INSERTed by the platform scope
and by the head's owner alone; never UPDATEd or DELETEd but by the platform scope.

The downgrade drops the table: every revision counts as never opened, so readers wait for the owner again.

Revision ID: 3c7b1e9a5d40
Revises: 8e3a6c1d9f27
Create Date: 2026-12-17 20:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3c7b1e9a5d40"
down_revision: str | Sequence[str] | None = "8e3a6c1d9f27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "artifact_page_openings"
HEADS = "artifact_heads"

PLATFORM = "'*' = ANY(choregos_current_orgs())"
ME = "choregos_utilisateur_courant()"
ORG = f"{PLATFORM} OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())"
#: The session reads the head: through the head's own policies, so as its owner or as a reader of it.
READ = f"{PLATFORM} OR EXISTS (SELECT 1 FROM {HEADS} h WHERE h.id = {TABLE}.head_id)"
#: Only the head's owner records that they opened a revision of it.
WRITE = f"{PLATFORM} OR EXISTS (SELECT 1 FROM {HEADS} h WHERE h.id = {TABLE}.head_id AND h.owner_user_id = {ME})"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("head_id", sa.String(length=36), nullable=False),
        sa.Column("revision_id", sa.String(length=36), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_artifact_page_openings_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["head_id"],
            [f"{HEADS}.id"],
            name=op.f("fk_artifact_page_openings_head_id_artifact_heads"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revision_id"],
            ["artifacts.id"],
            name=op.f("fk_artifact_page_openings_revision_id_artifacts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_artifact_page_openings")),
        sa.UniqueConstraint("revision_id", name=op.f("uq_artifact_page_openings_revision_id")),
    )
    op.create_index(op.f("ix_artifact_page_openings_org_id"), TABLE, ["org_id"], unique=False)
    op.create_index(op.f("ix_artifact_page_openings_head_id"), TABLE, ["head_id"], unique=False)
    if not _postgres():
        return
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {TABLE}_org_isolation ON {TABLE} USING ({ORG})")
    prefix = f"{TABLE}_head"
    op.execute(f"CREATE POLICY {prefix}_select ON {TABLE} AS RESTRICTIVE FOR SELECT USING ({READ})")
    op.execute(f"CREATE POLICY {prefix}_insert ON {TABLE} AS RESTRICTIVE FOR INSERT WITH CHECK ({WRITE})")
    op.execute(
        f"CREATE POLICY {prefix}_update ON {TABLE} AS RESTRICTIVE FOR UPDATE USING ({PLATFORM}) WITH CHECK ({PLATFORM})"
    )
    op.execute(f"CREATE POLICY {prefix}_delete ON {TABLE} AS RESTRICTIVE FOR DELETE USING ({PLATFORM})")


def downgrade() -> None:
    if _postgres():
        for command in ("select", "insert", "update", "delete"):
            op.execute(f"DROP POLICY IF EXISTS {TABLE}_head_{command} ON {TABLE}")
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index(op.f("ix_artifact_page_openings_head_id"), table_name=TABLE)
    op.drop_index(op.f("ix_artifact_page_openings_org_id"), table_name=TABLE)
    op.drop_table(TABLE)
