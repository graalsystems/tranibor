# SPDX-License-Identifier: Apache-2.0
"""An artifact is shared by grant: `artifact_grants`, `artifact_reads`, what a head publishes
(`artifact_heads.published_at`, `published_title`, `published_layout`), and the policies that let a reader
read the published version (S95-06, ADR 0295 §7, §9 and §11)

`artifact_grants` has the shape of `knowledge_grants` (ADR 0081) plus `owner_user_id`, the head's owner: the
policy of the grants names the owner without reading `artifact_heads`, whose policy reads the grants.
`artifact_reads` holds one row per (head, version, reader): what makes `artifact.read` the audit row of a
first read only. `published_at` says when `published_version` last moved, `published_title` and
`published_layout` the title and the layout the head had then: what a reader is shown, whatever is written
to the head afterwards.

On PostgreSQL, S95-02's two owner-only policies become one policy per command:

- a head is SELECTed by the platform scope, by its owner, and by a session that reads one of its grants
  while a version is published. A grant is read by the platform scope, by the head's owner and by a session
  whose `app.current_subjects` (a JSON array the API sets, as it sets `app.current_user`) names the grant's
  subject as `<org id>:<subject type>:<subject>`: a reader never reads the grants that name someone else;
- a head's revision is SELECTed by the platform scope, by the head's owner, and, for a head the session
  reads, when its version is the head's `published_version`: one row, never the others;
- a head, a revision and a grant are INSERTed, UPDATEd and DELETEd by the platform scope and the owner only,
  and a grant is written only on a head its `owner_user_id` owns;
- a first read is its reader's own row, and is written only for a head and a version the session reads.

The grants' policy calls `tranibor_current_subjects()` itself, not `(SELECT ...)`, which would be read once per
statement: a sub-query there makes PostgreSQL refuse every write of a grant (infinite recursion), because the
check of a grant reads the heads, whose policy reads the grants. The rows it is asked of are few: those an
index on the head, or on the organisation and the subject, already found.

The downgrade drops the two tables and the three columns, and gives the two owner-only policies back: what was
shared is its owner's alone again, and `published_version` keeps its value, which nothing reads any more.

Revision ID: 3b9d5f7a1c84
Revises: 7c1e4b9a2d63
Create Date: 2026-12-13 18:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3b9d5f7a1c84"
down_revision: str | Sequence[str] | None = "7c1e4b9a2d63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HEADS = "artifact_heads"
REVISIONS = "artifacts"
GRANTS = "artifact_grants"
READS = "artifact_reads"

PLATFORM = "'*' = ANY(choregos_current_orgs())"
ME = "choregos_utilisateur_courant()"
ORG = f"{PLATFORM} OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())"

#: The subjects the session says it is (`app.current_subjects`, a JSON array of text); none when unset.
CURRENT_SUBJECTS = """
CREATE OR REPLACE FUNCTION tranibor_current_subjects() RETURNS text[] AS $$
  SELECT COALESCE(
    ARRAY(
      SELECT jsonb_array_elements_text(
        COALESCE(NULLIF(current_setting('app.current_subjects', true), ''), '[]')::jsonb
      )
    ),
    ARRAY[]::text[]
  )
$$ LANGUAGE sql STABLE;
"""

HEAD_OWNER = f"{PLATFORM} OR owner_user_id = {ME}"
HEAD_READER = f"""
{HEAD_OWNER}
OR (
  published_version IS NOT NULL
  AND EXISTS (SELECT 1 FROM {GRANTS} g WHERE g.head_id = {HEADS}.id)
)
"""
REVISION_OWNER = f"""
{PLATFORM}
OR head_id IS NULL
OR EXISTS (SELECT 1 FROM {HEADS} h WHERE h.id = {REVISIONS}.head_id AND h.owner_user_id = {ME})
"""
REVISION_READER = f"""
{PLATFORM}
OR head_id IS NULL
OR EXISTS (
  SELECT 1 FROM {HEADS} h
  WHERE h.id = {REVISIONS}.head_id
    AND (h.owner_user_id = {ME} OR h.published_version = {REVISIONS}.version)
)
"""
GRANT_OWNER = f"{PLATFORM} OR owner_user_id = {ME}"
GRANT_READER = f"""
{GRANT_OWNER}
OR (org_id || ':' || subject_type || ':' || subject) = ANY(tranibor_current_subjects())
"""
#: A grant is written on a head its `owner_user_id` owns: nobody grants themselves another person's head.
GRANT_WRITTEN = f"""
{PLATFORM}
OR (
  owner_user_id = {ME}
  AND EXISTS (SELECT 1 FROM {HEADS} h WHERE h.id = {GRANTS}.head_id AND h.owner_user_id = {ME})
)
"""

#: A first read is its reader's own row. It is written for the version a head the session reads publishes:
#: the head is read through its own policies, so a session marks nothing it cannot see.
READ_OWN = f"{PLATFORM} OR reader_user_id = {ME}"
READ_WRITTEN = f"""
{PLATFORM}
OR (
  reader_user_id = {ME}
  AND EXISTS (
    SELECT 1 FROM {HEADS} h WHERE h.id = {READS}.head_id AND h.published_version = {READS}.version
  )
)
"""

#: S95-02's policies, which the downgrade gives back.
HEAD_OWNER_ONLY = f"CREATE POLICY {HEADS}_owner_only ON {HEADS} AS RESTRICTIVE USING ({HEAD_OWNER})"
REVISION_OWNER_ONLY = (
    f"CREATE POLICY {REVISIONS}_head_owner_only ON {REVISIONS} AS RESTRICTIVE USING ({REVISION_OWNER})"
)


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _per_command(table: str, prefix: str, read: str, write: str, written: str | None = None) -> list[str]:
    """One restrictive policy per command: who reads, and who writes (`written`: what a written row must
    also be; by default what `write` says)."""
    check = written or write
    return [
        f"CREATE POLICY {prefix}_select ON {table} AS RESTRICTIVE FOR SELECT USING ({read})",
        f"CREATE POLICY {prefix}_insert ON {table} AS RESTRICTIVE FOR INSERT WITH CHECK ({check})",
        f"CREATE POLICY {prefix}_update ON {table} AS RESTRICTIVE FOR UPDATE USING ({write}) "
        f"WITH CHECK ({check})",
        f"CREATE POLICY {prefix}_delete ON {table} AS RESTRICTIVE FOR DELETE USING ({write})",
    ]


def _drop_per_command(table: str, prefix: str) -> None:
    for command in ("select", "insert", "update", "delete"):
        op.execute(f"DROP POLICY IF EXISTS {prefix}_{command} ON {table}")


def upgrade() -> None:
    with op.batch_alter_table(HEADS) as batch:
        batch.add_column(sa.Column("published_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("published_title", sa.String(length=300), nullable=True))
        batch.add_column(sa.Column("published_layout", sa.String(length=16), nullable=True))

    op.create_table(
        GRANTS,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("head_id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("subject_type", sa.String(length=16), nullable=False),
        sa.Column("subject", sa.String(length=320), nullable=False),
        sa.Column("role", sa.String(length=16), server_default="viewer", nullable=False),
        sa.Column("created_by", sa.String(length=200), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_artifact_grants_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["head_id"],
            [f"{HEADS}.id"],
            name=op.f("fk_artifact_grants_head_id_artifact_heads"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_artifact_grants_owner_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_artifact_grants")),
        sa.UniqueConstraint("head_id", "subject_type", "subject", name="uq_artifact_grants_subject"),
    )
    op.create_index(op.f("ix_artifact_grants_org_id"), GRANTS, ["org_id"], unique=False)
    op.create_index(op.f("ix_artifact_grants_head_id"), GRANTS, ["head_id"], unique=False)
    op.create_index(op.f("ix_artifact_grants_owner_user_id"), GRANTS, ["owner_user_id"], unique=False)
    op.create_index("ix_artifact_grants_named", GRANTS, ["org_id", "subject_type", "subject"], unique=False)

    op.create_table(
        READS,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("head_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("reader_user_id", sa.String(length=36), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_artifact_reads_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["head_id"],
            [f"{HEADS}.id"],
            name=op.f("fk_artifact_reads_head_id_artifact_heads"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reader_user_id"],
            ["users.id"],
            name=op.f("fk_artifact_reads_reader_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_artifact_reads")),
        sa.UniqueConstraint("head_id", "version", "reader_user_id", name="uq_artifact_reads_reader"),
    )
    op.create_index(op.f("ix_artifact_reads_org_id"), READS, ["org_id"], unique=False)
    op.create_index(op.f("ix_artifact_reads_head_id"), READS, ["head_id"], unique=False)
    op.create_index(op.f("ix_artifact_reads_reader_user_id"), READS, ["reader_user_id"], unique=False)

    if not _postgres():
        return
    op.execute(CURRENT_SUBJECTS)
    for table in (GRANTS, READS):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {table}_org_isolation ON {table} USING ({ORG})")
    for statement in _per_command(GRANTS, f"{GRANTS}_named", GRANT_READER, GRANT_OWNER, GRANT_WRITTEN):
        op.execute(statement)
    op.execute(
        f"CREATE POLICY {READS}_reader_only ON {READS} AS RESTRICTIVE "
        f"USING ({READ_OWN}) WITH CHECK ({READ_WRITTEN})"
    )
    op.execute(f"DROP POLICY IF EXISTS {HEADS}_owner_only ON {HEADS}")
    for statement in _per_command(HEADS, f"{HEADS}_shared", HEAD_READER, HEAD_OWNER):
        op.execute(statement)
    op.execute(f"DROP POLICY IF EXISTS {REVISIONS}_head_owner_only ON {REVISIONS}")
    for statement in _per_command(REVISIONS, f"{REVISIONS}_head_shared", REVISION_READER, REVISION_OWNER):
        op.execute(statement)


def downgrade() -> None:
    if _postgres():
        _drop_per_command(REVISIONS, f"{REVISIONS}_head_shared")
        _drop_per_command(HEADS, f"{HEADS}_shared")
        op.execute(HEAD_OWNER_ONLY)
        op.execute(REVISION_OWNER_ONLY)
        op.execute(f"DROP POLICY IF EXISTS {READS}_reader_only ON {READS}")
        _drop_per_command(GRANTS, f"{GRANTS}_named")
        for table in (GRANTS, READS):
            op.execute(f"DROP POLICY IF EXISTS {table}_org_isolation ON {table}")
    op.drop_index(op.f("ix_artifact_reads_reader_user_id"), table_name=READS)
    op.drop_index(op.f("ix_artifact_reads_head_id"), table_name=READS)
    op.drop_index(op.f("ix_artifact_reads_org_id"), table_name=READS)
    op.drop_table(READS)
    op.drop_index("ix_artifact_grants_named", table_name=GRANTS)
    op.drop_index(op.f("ix_artifact_grants_owner_user_id"), table_name=GRANTS)
    op.drop_index(op.f("ix_artifact_grants_head_id"), table_name=GRANTS)
    op.drop_index(op.f("ix_artifact_grants_org_id"), table_name=GRANTS)
    op.drop_table(GRANTS)
    if _postgres():
        op.execute("DROP FUNCTION IF EXISTS tranibor_current_subjects()")
    with op.batch_alter_table(HEADS) as batch:
        batch.drop_column("published_layout")
        batch.drop_column("published_title")
        batch.drop_column("published_at")
