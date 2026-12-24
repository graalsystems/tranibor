# SPDX-License-Identifier: Apache-2.0
"""A document's original may live in the object store (ADR 0365): `knowledge_documents.object_key` and
`content_sha256`, the `object_deletions` ledger, and the triggers that fill it.

Additive: an older replica keeps writing `content`, which is read first. Nothing moves here; the move is
`tranibor-admin originals move`.

Revision ID: 2d9f5b7e1a83
Revises: 9c4e2a7b1d58
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "2d9f5b7e1a83"
down_revision: str | None = "9c4e2a7b1d58"
branch_labels = None
depends_on = None

TABLE = "object_deletions"
DOCUMENTS = "knowledge_documents"
TRIGGERS = ("knowledge_documents_object_deleted", "knowledge_documents_object_replaced")
PLATFORM = "'*' = ANY(choregos_current_orgs())"
#: A key of the organisation of the document that held it: the only ones a trigger writes down.
OWN_KEY = "OLD.object_key LIKE 'knowledge/' || OLD.org_id || '/%'"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    op.add_column(DOCUMENTS, sa.Column("object_key", sa.String(length=200), nullable=True))
    op.add_column(DOCUMENTS, sa.Column("content_sha256", sa.String(length=64), nullable=True))
    op.create_index("ix_knowledge_documents_object_key", DOCUMENTS, ["object_key"], unique=False)
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("not_before", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_object_deletions")),
        sa.CheckConstraint("key LIKE 'knowledge/%'", name=op.f("ck_object_deletions_knowledge_key")),
    )
    if not _postgres():
        op.execute(
            f"CREATE TRIGGER {TRIGGERS[0]} AFTER DELETE ON {DOCUMENTS} "
            f"FOR EACH ROW WHEN {OWN_KEY} "
            f"BEGIN INSERT INTO {TABLE} (key) VALUES (OLD.object_key); END"
        )
        op.execute(
            f"CREATE TRIGGER {TRIGGERS[1]} AFTER UPDATE OF object_key ON {DOCUMENTS} "
            f"FOR EACH ROW WHEN {OWN_KEY} AND OLD.object_key IS NOT NEW.object_key "
            f"BEGIN INSERT INTO {TABLE} (key) VALUES (OLD.object_key); END"
        )
        return
    # A session of an organisation may only ADD a row, for a key of an organisation it is in; reading and
    # removing are the platform's. The sweeper deletes no object a document still names, whoever wrote the row.
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {TABLE}_platform ON {TABLE} USING ({PLATFORM})")
    op.execute(
        f"CREATE POLICY {TABLE}_record ON {TABLE} FOR INSERT WITH CHECK ("
        "key LIKE 'knowledge/%' AND choregos_org_slug(split_part(key, '/', 2)) = ANY(choregos_current_orgs()))"
    )
    # The trigger writes under the platform's scope, set for its insert alone: when an organisation is
    # deleted, its row is gone before the cascade's triggers run, and the policy above would refuse them.
    # What it writes is bounded by its WHEN clause: the key the removed row held, of that row's organisation.
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION tranibor_record_object_deletion() RETURNS trigger AS $$
        DECLARE before_ text := coalesce(current_setting('app.current_orgs', true), '');
        BEGIN
          PERFORM set_config('app.current_orgs', '*', true);
          INSERT INTO {TABLE} (key) VALUES (OLD.object_key);
          PERFORM set_config('app.current_orgs', before_, true);
          RETURN NULL;
        END
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        f"CREATE TRIGGER {TRIGGERS[0]} AFTER DELETE ON {DOCUMENTS} FOR EACH ROW "
        f"WHEN ({OWN_KEY}) EXECUTE FUNCTION tranibor_record_object_deletion()"
    )
    op.execute(
        f"CREATE TRIGGER {TRIGGERS[1]} AFTER UPDATE OF object_key ON {DOCUMENTS} FOR EACH ROW "
        f"WHEN ({OWN_KEY} AND OLD.object_key IS DISTINCT FROM NEW.object_key) "
        "EXECUTE FUNCTION tranibor_record_object_deletion()"
    )


def downgrade() -> None:
    held = op.get_bind().execute(
        sa.text(f"SELECT count(*) FROM {DOCUMENTS} WHERE object_key IS NOT NULL AND content IS NULL")
    )
    if held.scalar_one():
        raise RuntimeError(
            "originals are in the object store: run `tranibor-admin originals restore --apply` first"
        )
    for trigger in TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {trigger}" + (f" ON {DOCUMENTS}" if _postgres() else ""))
    if _postgres():
        op.execute("DROP FUNCTION IF EXISTS tranibor_record_object_deletion()")
    op.drop_table(TABLE)
    op.drop_index("ix_knowledge_documents_object_key", table_name=DOCUMENTS)
    op.drop_column(DOCUMENTS, "content_sha256")
    op.drop_column(DOCUMENTS, "object_key")
