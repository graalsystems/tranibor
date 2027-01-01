# SPDX-License-Identifier: Apache-2.0
"""A work item's responsible person may come from the project's own rule (S89-98, ADR 0403)

`responsible_source` (`work_items`) and `source` (`work_item_responsibility`) accept `default`: the project's
rule named the holder because nobody else did. The two checks are written again with one more value; no row is
read or written. The open work items nobody holds are given by the API's own sweep once it runs, each with its
history row, its audit row and its event, which a migration would not leave.

An older replica never writes the new value and serves it as it reads it, except that its answer's schema does
not know it: during a rolling upgrade, a work item given by default answers an error there until the replica is
replaced.

The downgrade puts the former checks back. A holder the rule named keeps the item: the source becomes `door`,
what a person named at birth has, in `work_items`; the history is append-only and is not rewritten, so the
former check is put back on it without judging the rows already there (PostgreSQL's `NOT VALID`; on SQLite the
wider check stays).

Revision ID: 5d1f8b3c7e29
Revises: 9a4c2e7b5d18
Create Date: 2026-12-31 21:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5d1f8b3c7e29"
down_revision: str | None = "9a4c2e7b5d18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FORMER = "('door', 'claim', 'handover', 'assign', 'tracker', 'trigger', 'launch', 'event')"
SOURCES = "('door', 'claim', 'handover', 'assign', 'tracker', 'trigger', 'launch', 'event', 'default')"
ITEMS = "work_items"
HISTORY = "work_item_responsibility"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _check(table: str, name: str, condition: str) -> None:
    with op.batch_alter_table(table) as batch:
        batch.drop_constraint(batch.f(name), type_="check")
        batch.create_check_constraint(batch.f(name), condition)


def upgrade() -> None:
    _check(ITEMS, "ck_work_items_responsible_source", f"responsible_source IN {SOURCES}")
    _check(HISTORY, f"ck_{HISTORY}_source", f"source IN {SOURCES}")


def downgrade() -> None:
    if _postgres():
        # Forced RLS: the migrating role sees no row without this (S39-27, S40-22e).
        op.get_bind().execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))
    op.execute(f"UPDATE {ITEMS} SET responsible_source = 'door' WHERE responsible_source = 'default'")
    _check(ITEMS, "ck_work_items_responsible_source", f"responsible_source IN {FORMER}")
    if _postgres():
        op.execute(f"ALTER TABLE {HISTORY} DROP CONSTRAINT ck_{HISTORY}_source")
        op.execute(
            f"ALTER TABLE {HISTORY} ADD CONSTRAINT ck_{HISTORY}_source CHECK (source IN {FORMER}) NOT VALID"
        )
