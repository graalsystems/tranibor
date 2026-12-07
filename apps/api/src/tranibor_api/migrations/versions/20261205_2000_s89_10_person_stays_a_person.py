# SPDX-License-Identifier: Apache-2.0
"""A person holding a membership does not become a machine account (S89-10, ADR 0242 §2)

`tranibor_sole_member_flip()` (migration `42cc5be65e2b`) refused a machine account holding a membership
becoming a second person. The other direction was open: a person holding a membership turned into a machine
account (`users.is_service` from false to true, raw SQL only: no route does it) stops counting as a person,
and another person can then join the installation. Now, when the `installation` row says `personal`, a user
who holds a membership may not change `is_service` in either direction while that would break the rule: true
to false beside another person (as before), false to true always (the same refusal, its message starting
with `tranibor_sole_member`, answered by the API as `one_person`).

The downgrade puts the function and the SQLite trigger back as `42cc5be65e2b` wrote them.

Revision ID: 5d1e7a90c4b2
Revises: 5d1b8e3a7c24
Create Date: 2026-12-05 20:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "5d1e7a90c4b2"
down_revision: str | None = "5d1b8e3a7c24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FLIP_FUNCTION = """
CREATE OR REPLACE FUNCTION tranibor_sole_member_flip() RETURNS trigger AS $$
DECLARE
  scope text;
  other text;
BEGIN
  IF NEW.is_service = OLD.is_service THEN
    RETURN NEW;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM installation WHERE posture = 'personal') THEN
    RETURN NEW;
  END IF;
  scope := current_setting('app.current_orgs', true);
  PERFORM set_config('app.current_orgs', '*', true);
  PERFORM 1 FROM installation FOR UPDATE;
  IF EXISTS (SELECT 1 FROM memberships m WHERE m.user_id = NEW.id) THEN
    IF NEW.is_service THEN
      PERFORM set_config('app.current_orgs', coalesce(scope, ''), true);
      RAISE EXCEPTION 'tranibor_sole_member: this installation is personal and holds one person (ADR 0242): '
        'user % holds a membership and may not stop being a person', NEW.id
        USING ERRCODE = 'check_violation';
    END IF;
    SELECT m.user_id INTO other FROM memberships m JOIN users u ON u.id = m.user_id
      WHERE m.user_id <> NEW.id AND NOT u.is_service
      LIMIT 1;
  END IF;
  PERFORM set_config('app.current_orgs', coalesce(scope, ''), true);
  IF other IS NOT NULL THEN
    RAISE EXCEPTION 'tranibor_sole_member: this installation is personal and holds one person (ADR 0242): '
      'user % already holds a membership, user % holds one and may not become a person', other, NEW.id
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$ LANGUAGE plpgsql;
"""

#: `tranibor_sole_member_flip()` as `42cc5be65e2b` wrote it, for the downgrade.
FLIP_FUNCTION_BEFORE = """
CREATE OR REPLACE FUNCTION tranibor_sole_member_flip() RETURNS trigger AS $$
DECLARE
  scope text;
  other text;
BEGIN
  IF NEW.is_service OR NOT OLD.is_service THEN
    RETURN NEW;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM installation WHERE posture = 'personal') THEN
    RETURN NEW;
  END IF;
  scope := current_setting('app.current_orgs', true);
  PERFORM set_config('app.current_orgs', '*', true);
  PERFORM 1 FROM installation FOR UPDATE;
  IF EXISTS (SELECT 1 FROM memberships m WHERE m.user_id = NEW.id) THEN
    SELECT m.user_id INTO other FROM memberships m JOIN users u ON u.id = m.user_id
      WHERE m.user_id <> NEW.id AND NOT u.is_service
      LIMIT 1;
  END IF;
  PERFORM set_config('app.current_orgs', coalesce(scope, ''), true);
  IF other IS NOT NULL THEN
    RAISE EXCEPTION 'tranibor_sole_member: this installation is personal and holds one person (ADR 0242): '
      'user % already holds a membership, user % holds one and may not become a person', other, NEW.id
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$ LANGUAGE plpgsql;
"""

SQLITE_TRIGGER = "users_sole_member_flip"
_REFUSAL = (
    "BEGIN SELECT RAISE(ABORT, 'tranibor_sole_member: this installation is personal and holds one person "
    "(ADR 0242): a user holding a membership may not become a second person or stop being the one'); END"
)
#: The same rule, as `tranibor_api.db.models.installation.SQLITE_TRIGGERS` lays it for `create_all()`.
SQLITE_BODY = (
    "BEFORE UPDATE OF is_service ON users FOR EACH ROW WHEN OLD.is_service <> NEW.is_service "
    "AND EXISTS (SELECT 1 FROM installation WHERE posture = 'personal') "
    "AND EXISTS (SELECT 1 FROM memberships WHERE user_id = NEW.id) "
    "AND (NEW.is_service OR EXISTS (SELECT 1 FROM memberships m "
    "JOIN users u ON u.id = m.user_id WHERE m.user_id <> NEW.id AND NOT u.is_service)) "
    + _REFUSAL
)
#: `42cc5be65e2b`'s trigger, for the downgrade.
SQLITE_BODY_BEFORE = (
    "BEFORE UPDATE OF is_service ON users FOR EACH ROW WHEN OLD.is_service AND NOT NEW.is_service "
    "AND EXISTS (SELECT 1 FROM installation WHERE posture = 'personal') "
    "AND EXISTS (SELECT 1 FROM memberships WHERE user_id = NEW.id) "
    "AND EXISTS (SELECT 1 FROM memberships m JOIN users u ON u.id = m.user_id "
    "WHERE m.user_id <> NEW.id AND NOT u.is_service) "
    + _REFUSAL
)


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _swap(function: str, body: str) -> None:
    if _postgres():
        op.execute(function)  # the trigger calls the function by name: replacing it is enough
        return
    op.execute(f"DROP TRIGGER IF EXISTS {SQLITE_TRIGGER}")
    op.execute(f"CREATE TRIGGER {SQLITE_TRIGGER} {body}")


def upgrade() -> None:
    _swap(FLIP_FUNCTION, SQLITE_BODY)


def downgrade() -> None:
    _swap(FLIP_FUNCTION_BEFORE, SQLITE_BODY_BEFORE)
