# SPDX-License-Identifier: Apache-2.0
"""A person's own API token may accept the work items offered to them (S89-100, ADR 0405)

`work_items.responsible_by_token` says the holder accepted through a token, which lends their subscription
only. Every acceptance already there was made in a session or through an agreement: `false`.

`accepted_by_self` of the history admits `api_token` beside the three session credentials. The person still
signs: a row whose signer is not its holder is refused as before.

The downgrade offers again what was accepted through a token. On PostgreSQL the history keeps its rows and the
former check is put back without reading them; SQLite rebuilds the table, so those rows are deleted there.

Revision ID: 4e9b1c7d2a68
Revises: 8f2a6c41d9b7
Create Date: 2027-01-01 20:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4e9b1c7d2a68"
down_revision: str | None = "8f2a6c41d9b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ITEMS = "work_items"
HISTORY = "work_item_responsibility"
SELF = f"ck_{HISTORY}_accepted_by_self"
BY_TOKEN = f"ck_{ITEMS}_responsible_by_token"


def _accepted_by_self(credentials: str) -> str:
    return (
        "(coalesce(state, '') <> 'accepted' OR (by_user_id IS NOT NULL AND by_user_id = to_user_id"
        f" AND via IN ({credentials})))"
        " OR (agreement_id IS NOT NULL AND by_user_id IS NULL AND via = 'system')"
    )


FORMER = _accepted_by_self("'cookie', 'frame', 'surface'")
WIDER = _accepted_by_self("'cookie', 'frame', 'surface', 'api_token'")


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _hold_history_to(check: str) -> None:
    """Every row to come is held to `check`; the rows there too, unless one breaks it, and then it stays
    unvalidated."""
    if not _postgres():
        with op.batch_alter_table(HISTORY) as batch:
            batch.drop_constraint(batch.f(SELF), type_="check")
            batch.create_check_constraint(batch.f(SELF), check)
        return
    connection = op.get_bind()
    connection.execute(sa.text(f"ALTER TABLE {HISTORY} DROP CONSTRAINT {SELF}"))
    connection.execute(sa.text(f"ALTER TABLE {HISTORY} ADD CONSTRAINT {SELF} CHECK ({check}) NOT VALID"))
    broken = connection.execute(sa.text(f"SELECT 1 FROM {HISTORY} WHERE NOT ({check}) LIMIT 1"))
    if broken.first() is None:
        connection.execute(sa.text(f"ALTER TABLE {HISTORY} VALIDATE CONSTRAINT {SELF}"))


def _read_every_row() -> None:
    if _postgres():  # forced RLS: the migrating role sees no row without this (S39-27, S40-22e)
        op.get_bind().execute(sa.text("SELECT set_config('app.current_orgs', '*', true)"))


def upgrade() -> None:
    _read_every_row()
    with op.batch_alter_table(ITEMS) as batch:
        batch.add_column(
            sa.Column("responsible_by_token", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.create_check_constraint(
            batch.f(BY_TOKEN),
            "NOT responsible_by_token OR (coalesce(responsible_state, '') = 'accepted'"
            " AND responsible_agreement_id IS NULL)",
        )
    _hold_history_to(WIDER)


def downgrade() -> None:
    _read_every_row()
    op.execute(f"UPDATE {ITEMS} SET responsible_state = 'offered', responsible_by_token = false "
               "WHERE responsible_by_token")
    if not _postgres():
        op.execute(f"DELETE FROM {HISTORY} WHERE state = 'accepted' AND via = 'api_token'")
    _hold_history_to(FORMER)
    with op.batch_alter_table(ITEMS) as batch:
        batch.drop_constraint(batch.f(BY_TOKEN), type_="check")
        batch.drop_column("responsible_by_token")
