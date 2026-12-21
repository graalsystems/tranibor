# SPDX-License-Identifier: Apache-2.0
"""A space follows its member: `projects.frozen_at`, and a user's deletion no longer cascades to their space
(S105-09, ADR 0348 §10)

A space is frozen while its owner holds no membership of its organisation: that state is derived from the
memberships, never stored. What is stored is WHEN it froze, which the retention needs to erase the space once
the organisation's `frozen_retention_days` have passed: `frozen_at`, written by `spaces.freeze` when the last
membership ends and cleared when the person comes back. A space frozen before this revision has none: the
retention's next pass dates it, so it waits its whole window from then.

`projects.owner_user_id` was `ON DELETE CASCADE`: deleting a user deleted their spaces, and with them, through
`cost_ledger.project_id`'s own cascade, every ledger line the spaces held, so the organisation's spend dropped.
It becomes `RESTRICT`: a user whose space remains is deleted only through `space_erasure.delete_user`, which
erases each space and keeps its lines as the organisation's own (ADR 0313's way).

On PostgreSQL no user could be deleted at all: deleting a `users` row has each foreign key that names it check
the referencing table with a `SELECT … FOR KEY SHARE`, run as that table's owner, and a row lock needs
`UPDATE` on at least one column. `work_item_responsibility`'s owner holds none since S89-75's guards took
`UPDATE` from every role (`20261201_1000_s89_75_responsibility_guards.py`). Its owner gets `UPDATE` on the
`id` column alone back: enough for the foreign keys' lock; every other column stays refused by privilege, and
any `UPDATE` a session sends, `id` included, is still refused by the append-only trigger (ADR 0247 §5).

On SQLite the foreign key is changed by recreating the table (`batch_alter_table`); the partial unique index of
spaces is dropped around it and made again, as the revision that created it wrote it. The downgrade gives the
cascade back and drops the column.

Revision ID: 5f2c8e1d7a40
Revises: d25f03454b93
Create Date: 2026-12-21 22:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5f2c8e1d7a40"
down_revision: str | None = "d25f03454b93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FK = "fk_projects_owner_user_id_users"
ONE_SPACE = "uq_projects_personal_owner"

#: `UPDATE` on `id` alone, to the history's owner (whoever ran the migrations): the role that owns the table runs
#: the foreign keys' lock.
GRANT_ID = """
DO $$
BEGIN
  EXECUTE format('GRANT UPDATE (id) ON work_item_responsibility TO %I',
    (SELECT tableowner FROM pg_tables
      WHERE tablename = 'work_item_responsibility' AND schemaname = current_schema()));
END
$$;
"""
REVOKE_ID = GRANT_ID.replace(
    "GRANT UPDATE (id) ON work_item_responsibility TO", "REVOKE UPDATE (id) ON work_item_responsibility FROM"
)


def _owner_key(ondelete: str) -> None:
    op.drop_index(ONE_SPACE, table_name="projects")
    with op.batch_alter_table("projects") as batch:
        batch.drop_constraint(FK, type_="foreignkey")
        batch.create_foreign_key(FK, "users", ["owner_user_id"], ["id"], ondelete=ondelete)
    op.create_index(
        ONE_SPACE,
        "projects",
        ["org_id", "owner_user_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'personal'"),
        sqlite_where=sa.text("kind = 'personal'"),
    )


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("frozen_at", sa.DateTime(timezone=True), nullable=True))
    _owner_key("RESTRICT")
    if op.get_bind().dialect.name == "postgresql":
        op.execute(GRANT_ID)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(REVOKE_ID)
    _owner_key("CASCADE")
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("frozen_at")
