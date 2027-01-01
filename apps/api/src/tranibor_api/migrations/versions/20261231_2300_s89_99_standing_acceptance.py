# SPDX-License-Identifier: Apache-2.0
"""A person accepts in advance the work items given to them (S89-99, ADR 0404)

`standing_acceptances` keeps the agreements: whose, for which project (none: every project they maintain), whose
work items, how many, until when. Its own checks hold that it was given in a person's session and that it ends.
Row-level security as every table keyed on an organisation.

`work_items.responsible_agreement_id` and `work_item_responsibility.agreement_id` name the agreement an item
was accepted through; both are null on every existing row.

**The history's check is widened for a named agreement only.** `accepted_by_self` still refuses an acceptance
the person did not make from their own session, unless the row names an agreement, and then nobody else may
sign it (`by_user_id` null, `via` `system`). A check cannot read another table, so on PostgreSQL a `BEFORE INSERT`
trigger refuses a row whose agreement is not that person's, not of that organisation, for another project, or
not in force at the row's date. SQLite has no such trigger: it is for development.

The downgrade ends the acceptances made through an agreement (the person is offered the item again), then
drops the columns and the table. A history row that names an agreement loses the name and is kept: the former
check is put back without reading the rows already there, and so is the wider one if this is applied again.

Revision ID: 7c3a9d1e5b42
Revises: 5d1f8b3c7e29
Create Date: 2026-12-31 23:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7c3a9d1e5b42"
down_revision: str | None = "5d1f8b3c7e29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "standing_acceptances"
ITEMS = "work_items"
HISTORY = "work_item_responsibility"
SELF = f"ck_{HISTORY}_accepted_by_self"
FORMER = (
    "coalesce(state, '') <> 'accepted' OR (by_user_id IS NOT NULL AND by_user_id = to_user_id"
    " AND via IN ('cookie', 'frame', 'surface'))"
)
ACCEPTED_BY_SELF = (
    f"({FORMER}) OR (agreement_id IS NOT NULL AND by_user_id IS NULL AND via = 'system')"
)
#: An agreement is named by an acceptance made as the system, and by nothing else.
NAMED = "agreement_id IS NULL OR (state = 'accepted' AND by_user_id IS NULL AND via = 'system')"

IN_FORCE_FUNCTION = f"""
CREATE OR REPLACE FUNCTION tranibor_acceptance_was_agreed() RETURNS trigger AS $$
BEGIN
  IF NEW.agreement_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM {TABLE} a JOIN projects p ON p.id = NEW.project_id
    WHERE a.id = NEW.agreement_id AND a.user_id = NEW.to_user_id AND a.org_id = p.org_id
      AND (a.project_id IS NULL OR a.project_id = NEW.project_id)
      AND a.given_at <= NEW.at AND a.expires_at > NEW.at AND a.revoked_at IS NULL
  ) THEN
    RAISE EXCEPTION 'nobody accepts for someone else: no agreement of this person covers this work item (ADR 0404)'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$ LANGUAGE plpgsql;
"""
TRIGGER = (
    f"CREATE TRIGGER {HISTORY}_agreed BEFORE INSERT ON {HISTORY} "
    "FOR EACH ROW EXECUTE FUNCTION tranibor_acceptance_was_agreed()"
)


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _widen_accepted_by_self() -> None:
    """Every row to come is held to it, and the rows already there too unless a downgrade left some whose
    agreement is no longer named: those are kept, and the check stays unvalidated."""
    connection = op.get_bind()
    connection.execute(sa.text(f"ALTER TABLE {HISTORY} ADD CONSTRAINT {SELF} CHECK ({ACCEPTED_BY_SELF}) NOT VALID"))
    connection.execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))  # forced RLS, as below
    unnamed = connection.execute(sa.text(f"SELECT 1 FROM {HISTORY} WHERE NOT ({ACCEPTED_BY_SELF}) LIMIT 1"))
    if unnamed.first() is None:
        connection.execute(sa.text(f"ALTER TABLE {HISTORY} VALIDATE CONSTRAINT {SELF}"))


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("openers", sa.String(length=16), nullable=False),
        sa.Column("max_open", sa.Integer(), nullable=False),
        sa.Column("via", sa.String(length=32), nullable=False),
        sa.Column("given_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("openers IN ('mine', 'maintainers', 'members')", name=op.f(f"ck_{TABLE}_openers")),
        sa.CheckConstraint(
            "via IN ('cookie', 'frame', 'surface')", name=op.f(f"ck_{TABLE}_given_in_a_session")
        ),
        sa.CheckConstraint("max_open >= 1 AND max_open <= 50", name=op.f(f"ck_{TABLE}_max_open")),
        sa.CheckConstraint("expires_at > given_at", name=op.f(f"ck_{TABLE}_ends")),
        sa.ForeignKeyConstraint(
            ["org_id"], ["organizations.id"], name=op.f(f"fk_{TABLE}_org_id_organizations"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f(f"fk_{TABLE}_user_id_users"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f(f"fk_{TABLE}_project_id_projects"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    for column in ("org_id", "user_id", "project_id"):
        op.create_index(op.f(f"ix_{TABLE}_{column}"), TABLE, [column], unique=False)
    op.create_index(
        f"uq_{TABLE}_in_force",
        TABLE,
        ["org_id", "user_id", sa.text("coalesce(project_id, '')")],
        unique=True,
        sqlite_where=sa.text("revoked_at IS NULL"),
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    with op.batch_alter_table(ITEMS) as batch:
        batch.add_column(sa.Column("responsible_agreement_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            batch.f(f"fk_{ITEMS}_responsible_agreement_id_{TABLE}"),
            TABLE,
            ["responsible_agreement_id"],
            ["id"],
        )
        batch.create_check_constraint(
            batch.f(f"ck_{ITEMS}_responsible_agreement"),
            "responsible_agreement_id IS NULL OR responsible_state = 'accepted'",
        )
    with op.batch_alter_table(HISTORY) as batch:
        batch.add_column(sa.Column("agreement_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            batch.f(f"fk_{HISTORY}_agreement_id_{TABLE}"), TABLE, ["agreement_id"], ["id"]
        )
        batch.create_check_constraint(batch.f(f"ck_{HISTORY}_agreement"), NAMED)
        batch.drop_constraint(batch.f(SELF), type_="check")
        if not _postgres():
            batch.create_check_constraint(batch.f(SELF), ACCEPTED_BY_SELF)
    if not _postgres():
        return
    _widen_accepted_by_self()
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY {TABLE}_org_isolation ON {TABLE}
        USING (
          '*' = ANY(choregos_current_orgs())
          OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())
        )
        """
    )
    op.execute(IN_FORCE_FUNCTION)
    op.execute(TRIGGER)


def downgrade() -> None:
    if _postgres():
        # Forced RLS: the migrating role sees no row without this (S39-27, S40-22e).
        op.get_bind().execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))
        op.execute(f"DROP TRIGGER IF EXISTS {HISTORY}_agreed ON {HISTORY}")
        op.execute("DROP FUNCTION IF EXISTS tranibor_acceptance_was_agreed()")
    op.execute(
        f"UPDATE {ITEMS} SET responsible_state = 'offered', responsible_agreement_id = NULL "
        "WHERE responsible_agreement_id IS NOT NULL"
    )
    if _postgres():
        op.execute(f"ALTER TABLE {HISTORY} DROP CONSTRAINT {SELF}")
        op.execute(f"ALTER TABLE {HISTORY} DROP CONSTRAINT ck_{HISTORY}_agreement")
        op.execute(f"ALTER TABLE {HISTORY} DROP COLUMN agreement_id")
        op.execute(f"ALTER TABLE {HISTORY} ADD CONSTRAINT {SELF} CHECK ({FORMER}) NOT VALID")
    else:
        # A rebuild copies the rows into the new table, where the former check would refuse them.
        op.execute(f"DELETE FROM {HISTORY} WHERE agreement_id IS NOT NULL")
        with op.batch_alter_table(HISTORY) as batch:
            batch.drop_constraint(batch.f(f"ck_{HISTORY}_agreement"), type_="check")
            batch.drop_constraint(batch.f(SELF), type_="check")
            batch.create_check_constraint(batch.f(SELF), FORMER)
            batch.drop_constraint(batch.f(f"fk_{HISTORY}_agreement_id_{TABLE}"), type_="foreignkey")
            batch.drop_column("agreement_id")
    with op.batch_alter_table(ITEMS) as batch:
        batch.drop_constraint(batch.f(f"ck_{ITEMS}_responsible_agreement"), type_="check")
        batch.drop_constraint(batch.f(f"fk_{ITEMS}_responsible_agreement_id_{TABLE}"), type_="foreignkey")
        batch.drop_column("responsible_agreement_id")
    if _postgres():
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    op.drop_index(f"uq_{TABLE}_in_force", table_name=TABLE)
    for column in ("project_id", "user_id", "org_id"):
        op.drop_index(op.f(f"ix_{TABLE}_{column}"), table_name=TABLE)
    op.drop_table(TABLE)
