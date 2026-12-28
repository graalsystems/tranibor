# SPDX-License-Identifier: Apache-2.0
"""A discussion on the cheap model keeps the one to go back to (ADR 0389): `agent_sessions.reduced_from`.

Additive: an older replica ignores it and goes on calling `model`, the cheaper one, until the discussion's
model is chosen again.

Revision ID: 8d2f4a6c1b90
Revises: 3c7a9e51d2b8
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "8d2f4a6c1b90"
down_revision: str | None = "3c7a9e51d2b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_sessions", sa.Column("reduced_from", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_sessions", "reduced_from")
