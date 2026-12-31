# SPDX-License-Identifier: Apache-2.0
"""A space's web search may accept an engine that reuses queries (ADR 0386, #4028)

`org_space_policies.search_query_reuse_allowed`: the organisation's space policy says whether a member's
space is served by a search engine that reuses queries, or does not say whether it does. Additive and false
for every existing organisation: nothing changes until an administrator says so, and never beyond the
organisation's ceiling. An older replica ignores the column, so during a rolling upgrade a space is served
such an engine only by the replicas that run this version. The downgrade drops the column: every space is
back to refusing such an engine.

Revision ID: 9a4c2e7b5d18
Revises: c5e7a1d94f36
Create Date: 2026-12-30 09:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9a4c2e7b5d18"
down_revision: str | None = "c5e7a1d94f36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("org_space_policies") as batch:
        batch.add_column(
            sa.Column("search_query_reuse_allowed", sa.Boolean(), server_default=sa.false(), nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("org_space_policies") as batch:
        batch.drop_column("search_query_reuse_allowed")
