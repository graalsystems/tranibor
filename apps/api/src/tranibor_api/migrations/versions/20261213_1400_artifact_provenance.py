# SPDX-License-Identifier: Apache-2.0
"""A revision records what it was made from: `artifacts.provenance`, `artifacts.restricted` (S95-05, ADR 0295 §10)

`provenance` is the snapshot a person's revision keeps of what its discussion had read when it was written:
references, never content (`services.artifact_provenance`). Null on every existing row, on a work item's
revision and on one written outside a discussion. `restricted` says the discussion had made a restricted read
(ADR 0114) by then; false on every existing row, and always false for a work item's revision, whose
restriction is its work item's mark.

Neither column changes what the row-level policies say: both live on rows the policies of `artifacts` already
cover. The downgrade drops both: what was recorded is lost, the revisions stay.

Revision ID: 7c1e4b9a2d63
Revises: de5dfdbf3083
Create Date: 2026-12-13 14:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "7c1e4b9a2d63"
down_revision: str | Sequence[str] | None = "de5dfdbf3083"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("artifacts") as batch:
        batch.add_column(sa.Column("provenance", Json(), nullable=True))
        batch.add_column(sa.Column("restricted", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("artifacts") as batch:
        batch.drop_column("restricted")
        batch.drop_column("provenance")
