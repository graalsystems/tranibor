# SPDX-License-Identifier: Apache-2.0
"""A trial run keeps the draft it runs: `runs.trial_spec` (S32-03, S91-28)

A trial is no registry agent's run (`agent_slug` empty), so the broker found no version to read the tools
from and a trial reached none of the connectors or profiles its draft names. The orchestrator now writes the
draft, as the API checked it, on the run. Null on every existing row and on every other run.

Revision ID: 9e4b2d7c1a35
Revises: 7d3a5c1e9b20
Create Date: 2026-12-19 13:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "9e4b2d7c1a35"
down_revision: str | None = "7d3a5c1e9b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("trial_spec", Json(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("trial_spec")
