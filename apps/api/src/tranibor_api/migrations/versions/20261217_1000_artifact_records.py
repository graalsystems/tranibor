# SPDX-License-Identifier: Apache-2.0
"""An artifact with data keeps its own records: `artifact_records`, under its head's row-level security (S97-09b,
ADR 0314 §2, §3 and §9)

One row per record of a collection a page declares: the head that keeps it, the collection and its scope, the
reader whose own it is for a private one (`owner_user_id`, null for a shared one), the id the page gave it, its
value, its version, and who wrote it last and when. A shared record is unique on its head, collection and id, a
private one on its head, collection, reader and id (two partial unique indexes: a null reader would not collide in
one). A record goes with its head and, for a private one, with its reader (foreign keys); `updated_by` holds no
foreign key, since it is pseudonymised when its writer's membership ends.

On PostgreSQL, the organisation's isolation as every table has it, and one restrictive policy per command:

- a record is SELECTed by the platform scope, and by a session that reads its head (the head's own policies, so
  its owner, or a reader whose stated subjects a grant names while a version is published) when it is shared or
  is the session's own private record: nobody, the head's owner included, reads another reader's private ones;
- a record is INSERTed, UPDATEd and DELETEd by the platform scope, and by a session that reads its head: its own
  private records, and a shared one when the session owns the head or a grant of role `editor` names it (the
  grants' own policy shows a session only the grants that name it). No grant holds that role before S97-09c.

The downgrade drops the table: the records go.

Revision ID: 8e3a6c1d9f27
Revises: f1aec240a62d
Create Date: 2026-12-17 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8e3a6c1d9f27"
down_revision: str | Sequence[str] | None = "f1aec240a62d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "artifact_records"
HEADS = "artifact_heads"
GRANTS = "artifact_grants"

PLATFORM = "'*' = ANY(choregos_current_orgs())"
ME = "choregos_utilisateur_courant()"
ORG = f"{PLATFORM} OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())"

#: The session reads the head: through the head's own policies, so as its owner or as a reader of it.
HEAD_READ = f"EXISTS (SELECT 1 FROM {HEADS} h WHERE h.id = {TABLE}.head_id)"
READ = f"""
{PLATFORM}
OR ({HEAD_READ} AND (scope = 'shared' OR owner_user_id = {ME}))
"""
#: A shared record is written by the head's owner, or by a session an `editor` grant names.
WRITES_SHARED = f"""
EXISTS (SELECT 1 FROM {HEADS} h WHERE h.id = {TABLE}.head_id AND h.owner_user_id = {ME})
OR EXISTS (SELECT 1 FROM {GRANTS} g WHERE g.head_id = {TABLE}.head_id AND g.role = 'editor')
"""
WRITE = f"""
{PLATFORM}
OR (
  {HEAD_READ}
  AND (
    (scope = 'private' AND owner_user_id = {ME})
    OR (scope = 'shared' AND ({WRITES_SHARED}))
  )
)
"""


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("head_id", sa.String(length=36), nullable=False),
        sa.Column("collection", sa.String(length=64), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=True),
        sa.Column("record_id", sa.String(length=64), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "(scope = 'shared' AND owner_user_id IS NULL) "
            "OR (scope = 'private' AND owner_user_id IS NOT NULL)",
            name=op.f("ck_artifact_records_shared_or_owned"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_artifact_records_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["head_id"],
            [f"{HEADS}.id"],
            name=op.f("fk_artifact_records_head_id_artifact_heads"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_artifact_records_owner_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_artifact_records")),
    )
    op.create_index(op.f("ix_artifact_records_org_id"), TABLE, ["org_id"], unique=False)
    op.create_index(op.f("ix_artifact_records_owner_user_id"), TABLE, ["owner_user_id"], unique=False)
    op.create_index(
        "ix_artifact_records_collection", TABLE, ["head_id", "collection", "created_at"], unique=False
    )
    op.create_index(
        "uq_artifact_records_shared",
        TABLE,
        ["head_id", "collection", "record_id"],
        unique=True,
        postgresql_where=sa.text("scope = 'shared'"),
        sqlite_where=sa.text("scope = 'shared'"),
    )
    op.create_index(
        "uq_artifact_records_private",
        TABLE,
        ["head_id", "collection", "owner_user_id", "record_id"],
        unique=True,
        postgresql_where=sa.text("scope = 'private'"),
        sqlite_where=sa.text("scope = 'private'"),
    )
    if not _postgres():
        return
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {TABLE}_org_isolation ON {TABLE} USING ({ORG})")
    prefix = f"{TABLE}_head"
    op.execute(f"CREATE POLICY {prefix}_select ON {TABLE} AS RESTRICTIVE FOR SELECT USING ({READ})")
    op.execute(f"CREATE POLICY {prefix}_insert ON {TABLE} AS RESTRICTIVE FOR INSERT WITH CHECK ({WRITE})")
    op.execute(
        f"CREATE POLICY {prefix}_update ON {TABLE} AS RESTRICTIVE FOR UPDATE USING ({WRITE}) WITH CHECK ({WRITE})"
    )
    op.execute(f"CREATE POLICY {prefix}_delete ON {TABLE} AS RESTRICTIVE FOR DELETE USING ({WRITE})")


def downgrade() -> None:
    if _postgres():
        for command in ("select", "insert", "update", "delete"):
            op.execute(f"DROP POLICY IF EXISTS {TABLE}_head_{command} ON {TABLE}")
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index("uq_artifact_records_private", table_name=TABLE)
    op.drop_index("uq_artifact_records_shared", table_name=TABLE)
    op.drop_index("ix_artifact_records_collection", table_name=TABLE)
    op.drop_index(op.f("ix_artifact_records_owner_user_id"), table_name=TABLE)
    op.drop_index(op.f("ix_artifact_records_org_id"), table_name=TABLE)
    op.drop_table(TABLE)
