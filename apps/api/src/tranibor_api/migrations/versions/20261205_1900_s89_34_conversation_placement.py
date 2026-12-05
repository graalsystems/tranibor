# SPDX-License-Identifier: Apache-2.0
"""A conversation records where its turns run (S89-34, ADR 0262 §11, ADR 0264 §10)

`agent_sessions` gains `placement`: `platform` or `personal_runner`, under a check, null on every existing row.
Null reads as `platform` (a conversation opened before this revision ran its turns on the platform's gateway,
and still does), so no row is rewritten and nothing is backfilled.

The plan's "cost_ledger.subscription" asks for nothing here: `cost_ledger.kind` is a free `String(16)` with no
check, and S89-19 already books a subscription turn as kind `subscription` (ADR 0264 §7). A second column
saying the same would be a second truth.

The table's row-level security is unchanged: the column is read and written under the policy
`agent_sessions` already has. The downgrade drops the column, and with it where each conversation ran.

Revision ID: 5d1b8e3a7c24
Revises: 183e4ef669ae
Create Date: 2026-12-05 19:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5d1b8e3a7c24"
down_revision: str | None = "183e4ef669ae"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PLACEMENTS = "placement IN ('platform', 'personal_runner')"


def upgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.add_column(sa.Column("placement", sa.String(length=16), nullable=True))
        batch.create_check_constraint(batch.f("ck_agent_sessions_placement"), PLACEMENTS)


def downgrade() -> None:
    with op.batch_alter_table("agent_sessions") as batch:
        batch.drop_constraint(batch.f("ck_agent_sessions_placement"), type_="check")
        batch.drop_column("placement")
