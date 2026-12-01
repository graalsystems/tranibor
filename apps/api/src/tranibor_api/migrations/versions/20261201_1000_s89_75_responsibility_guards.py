# SPDX-License-Identifier: Apache-2.0
"""The history of who held a work item says only what happened, and stays as written (S89-75, ADR 0247 §2, §5)

The first revision (`44d3e4e20337`) left four guarantees to the code that writes the history. From this one,
the database holds them:

- **an acceptance is the person's own gesture, from their own session** (ADR 0247 §2): a row of
  `work_item_responsibility` whose state is `accepted` names who made the change, that person is the one who
  holds the item after it, and the credential is a person session's (`cookie`, `frame` or `surface`, the
  `PERSON_CREDENTIALS` of `decision_session.py`). Nobody accepts for someone else, nor through a token or as
  the system: `ck_work_item_responsibility_accepted_by_self`;
- **a row names a source exactly when it names a holder**, as the four columns of `work_items` are null
  together: `ck_work_item_responsibility_named_source`;
- **a row names a work item of its own project**: the append policy also checks that `project_id` is the
  work item's, read under the session's row-level security (a work item the session cannot see gives `NULL`,
  and the row is refused, whatever the scope). Without it, a session of `a` could add to `a`'s history a row
  that names `b`'s work item, which `a` would then read and `b`'s deletion would take away;
- **only ever added to, beyond row-level security** (ADR 0182's precedent for evidence): `UPDATE` and
  `TRUNCATE` are revoked from the table's owner (the API's role, which runs the migrations) and from everyone
  else, and a `BEFORE UPDATE OR DELETE` trigger (`tranibor_responsibility_append_only`) refuses both whatever
  the privileges and the policies say, so lifting the forced row-level security off the table is not enough.
  One `DELETE` passes: the cascade of a work item's or a project's deletion, recognised by being fired from a
  foreign key's trigger once that work item's or that project's row is gone.

SQLite gets the two checks; the policy, the privileges and the trigger are PostgreSQL's. No row is written,
and the rows already written hold: the only writer so far (S89-78, a tracker's offer) names a holder with
its state and source, as the system, and never accepts.

The downgrade drops the trigger and its function, gives `UPDATE` and `TRUNCATE` back to the table's owner,
puts the first revision's append policy back and drops the two checks.

Revision ID: 183e4ef669ae
Revises: c39d67392660
Create Date: 2026-12-01 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "183e4ef669ae"
down_revision: str | None = "c39d67392660"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "work_item_responsibility"
NAMED_SOURCE = "(to_user_id IS NULL) = (source IS NULL)"
ACCEPTED_BY_SELF = (
    "coalesce(state, '') <> 'accepted' OR (by_user_id IS NOT NULL AND by_user_id = to_user_id"
    " AND via IN ('cookie', 'frame', 'surface'))"
)
IN_SCOPE = (
    "('*' = ANY(choregos_current_orgs()) OR choregos_project_org(project_id) = ANY(choregos_current_orgs()))"
)
#: The work item's own project, read under the session's row-level security on `work_items`.
ITS_OWN_PROJECT = f"project_id = (SELECT w.project_id FROM work_items w WHERE w.id = {TABLE}.work_item_id)"
APPEND = f"ALTER POLICY {TABLE}_append ON {TABLE} WITH CHECK ({IN_SCOPE} AND {ITS_OWN_PROJECT})"
FIRST_APPEND = f"ALTER POLICY {TABLE}_append ON {TABLE} WITH CHECK {IN_SCOPE}"

#: Append-only. The one `DELETE` let through is a cascade (fired from a foreign key's own trigger, so at
#: depth 2 or more) once the row's work item or project is gone: a deletion of either takes its history with
#: it. A `DELETE` or an `UPDATE` a session sends is at depth 1 and refused, whoever sends it.
APPEND_ONLY_FUNCTION = """
CREATE OR REPLACE FUNCTION tranibor_responsibility_append_only() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' AND pg_trigger_depth() > 1
     AND (NOT EXISTS (SELECT 1 FROM work_items w WHERE w.id = OLD.work_item_id)
          OR NOT EXISTS (SELECT 1 FROM projects p WHERE p.id = OLD.project_id)) THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION '%: the history of who held a work item is append-only, % refused (ADR 0247 §5)',
    TG_TABLE_NAME, TG_OP USING ERRCODE = 'insufficient_privilege';
END
$$ LANGUAGE plpgsql;
"""
TRIGGER = (
    f"CREATE TRIGGER {TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE} "
    "FOR EACH ROW EXECUTE FUNCTION tranibor_responsibility_append_only()"
)

#: `UPDATE` and `TRUNCATE` taken from every role that holds them on the table, its owner included (the
#: owner's default privileges are made explicit, then revoked), as `20261117_2300_audit_chain.py` does. The
#: owner may grant them back: that is a `GRANT` the application never sends, and the trigger still refuses.
REVOKE = f"""
DO $$
DECLARE holder text;
BEGIN
  FOR holder IN
    SELECT DISTINCT pg_get_userbyid(a.grantee) FROM pg_class c,
      aclexplode(coalesce(c.relacl, acldefault('r', c.relowner))) a
    WHERE c.oid = '{TABLE}'::regclass AND a.privilege_type IN ('UPDATE', 'TRUNCATE') AND a.grantee <> 0
  LOOP
    EXECUTE format('REVOKE UPDATE, TRUNCATE ON {TABLE} FROM %I', holder);
  END LOOP;
  REVOKE UPDATE, TRUNCATE ON {TABLE} FROM PUBLIC;
END
$$;
"""

#: The downgrade gives the table's owner back what `REVOKE` took from it.
GRANT_BACK = f"""
DO $$
BEGIN
  EXECUTE format('GRANT UPDATE, TRUNCATE ON {TABLE} TO %I',
    (SELECT tableowner FROM pg_tables WHERE tablename = '{TABLE}' AND schemaname = current_schema()));
END
$$;
"""


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.create_check_constraint(batch.f(f"ck_{TABLE}_named_source"), NAMED_SOURCE)
        batch.create_check_constraint(batch.f(f"ck_{TABLE}_accepted_by_self"), ACCEPTED_BY_SELF)
    if not _postgres():
        return
    op.execute(APPEND)
    op.execute(APPEND_ONLY_FUNCTION)
    op.execute(TRIGGER)
    op.execute(REVOKE)


def downgrade() -> None:
    if _postgres():
        op.execute(f"DROP TRIGGER IF EXISTS {TABLE}_append_only ON {TABLE}")
        op.execute("DROP FUNCTION IF EXISTS tranibor_responsibility_append_only()")
        op.execute(GRANT_BACK)
        op.execute(FIRST_APPEND)
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(batch.f(f"ck_{TABLE}_accepted_by_self"), type_="check")
        batch.drop_constraint(batch.f(f"ck_{TABLE}_named_source"), type_="check")
