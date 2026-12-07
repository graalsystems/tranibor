# SPDX-License-Identifier: Apache-2.0
"""A run records where it was placed, on which credential, and for whom (S89-18, ADR 0262 §7, ADR 0264 §1)

`runs` gains four columns, null on every existing row (nothing placed a run before this revision):

- `executed_at`: `platform`, or `outpost:<id>` for the work owner's personal runner; a check keeps it one of
  the two shapes;
- `credential`: `gateway` or `subscription`, under a check;
- `work_owner_user_id`: whose run it is (a user, `SET NULL`: a snapshot that outlives nobody's deletion; a
  personal space's runs go with their space when its owner is deleted);
- `on_behalf_of`: for whom it acts (`initiator:<user_id>`, later `responsible:` or `delegation:`).

The run's row-level security is unchanged: the columns are read and written under the policy `runs` already
has. New columns, no row written: nothing to scope. The downgrade drops the four, and with them where every
placed run executed.

Revision ID: c39d67392660
Revises: 44d3e4e20337
Create Date: 2026-11-27 19:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c39d67392660"
down_revision: str | None = "44d3e4e20337"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EXECUTED_AT = "executed_at = 'platform' OR (executed_at LIKE 'outpost:%' AND length(executed_at) > 8)"
CREDENTIALS = "credential IN ('gateway', 'subscription')"


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("executed_at", sa.String(length=160), nullable=True))
        batch.add_column(sa.Column("credential", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("work_owner_user_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("on_behalf_of", sa.String(length=255), nullable=True))
        batch.create_foreign_key(
            batch.f("fk_runs_work_owner_user_id_users"),
            "users",
            ["work_owner_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index(batch.f("ix_runs_work_owner_user_id"), ["work_owner_user_id"], unique=False)
        batch.create_check_constraint(batch.f("ck_runs_executed_at"), EXECUTED_AT)
        batch.create_check_constraint(batch.f("ck_runs_credential"), CREDENTIALS)


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_constraint(batch.f("ck_runs_credential"), type_="check")
        batch.drop_constraint(batch.f("ck_runs_executed_at"), type_="check")
        batch.drop_index(batch.f("ix_runs_work_owner_user_id"))
        batch.drop_constraint(batch.f("fk_runs_work_owner_user_id_users"), type_="foreignkey")
        batch.drop_column("on_behalf_of")
        batch.drop_column("work_owner_user_id")
        batch.drop_column("credential")
        batch.drop_column("executed_at")
