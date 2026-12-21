# SPDX-License-Identifier: Apache-2.0
"""Every member of an organisation has their space (S105-03, ADR 0348 §3)

Until 0.34 a space was created the first time its person needed one (their first discussion, task or event
rule); since S105-03 it is created with the membership. This migration creates the space of every person who
holds a membership in an organisation (on it or on one of its projects) and has none there, with the slug and
the name `services.spaces` gives one (`personal_slug`, `space_name`). A machine account gets none.

Idempotent and replayable: a member who has their space is not selected, and the insert does nothing on a
conflict with the unique index `uq_projects_personal_owner` (or the slug's). Nothing to undo: a space created
here is the one the previous release would have created at its person's first discussion.

Revision ID: d97e67b6bcb1
Revises: 3e9b7a1d5c42
Create Date: 2026-12-21 13:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json, uuid7

revision: str = "d97e67b6bcb1"
down_revision: str | None = "3e9b7a1d5c42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The members of each organisation who have no space there, persons only.
MISSING = """
SELECT DISTINCT m.org_id AS org_id, o.slug AS org_slug, u.id AS user_id, u.display_name AS display_name,
       u.email AS email
FROM memberships m
JOIN users u ON u.id = m.user_id
JOIN organizations o ON o.id = m.org_id
WHERE u.is_service = :no
  AND NOT EXISTS (
    SELECT 1 FROM projects p WHERE p.org_id = m.org_id AND p.kind = 'personal' AND p.owner_user_id = u.id
  )
ORDER BY m.org_id, u.id
"""

INSERT = """
INSERT INTO projects (id, org_id, slug, name, config, status, provision_state, workflow_routing, routing_hints,
                      kind, owner_user_id, created_at, updated_at)
VALUES (:id, :org_id, :slug, :name, :config, 'active', :empty, :none, :empty, 'personal', :owner, :now, :now)
ON CONFLICT DO NOTHING
"""


def upgrade_rows(connection: Any) -> int:
    """Creates the missing spaces; returns how many."""
    from tranibor_api.services.spaces import personal_slug, space_name

    insert = sa.text(INSERT).bindparams(
        sa.bindparam("config", type_=Json()),
        sa.bindparam("empty", type_=Json()),
        sa.bindparam("none", type_=Json()),
        sa.bindparam("now", type_=sa.DateTime(timezone=True)),
    )
    missing = connection.execute(
        sa.text(MISSING).bindparams(sa.bindparam("no", type_=sa.Boolean())), {"no": False}
    ).all()
    now = datetime.now(UTC)
    created = 0
    for row in missing:
        slug = personal_slug(row.user_id)
        result = connection.execute(
            insert,
            {
                "id": uuid7(),
                "org_id": row.org_id,
                "slug": slug,
                "name": space_name(row.display_name, row.email),
                "config": {"org": row.org_slug, "slug": slug},
                "empty": {},
                "none": [],
                "owner": row.user_id,
                "now": now,
            },
        )
        created += int(result.rowcount or 0)
    return created


def upgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        # Forced RLS: the migrating role sees no row without this (S39-27, S40-22e), and a space is read by
        # its owner only, unless in the platform scope (ADR 0134).
        connection.execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))
    upgrade_rows(connection)


def downgrade() -> None:
    """Nothing to undo: the previous release would have created the same spaces at their first use."""
