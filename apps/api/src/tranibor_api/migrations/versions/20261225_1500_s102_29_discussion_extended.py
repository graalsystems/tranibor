# SPDX-License-Identifier: Apache-2.0
"""A person extends their discussion's cap (S102-29): `agent_sessions.extended_usd`, what they added to it.

Additive: an older replica ignores it and refuses at the former cap.

Revision ID: 5b8e1d3f7a26
Revises: 9a4c7e2d5b18
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "5b8e1d3f7a26"
down_revision: str | None = "9a4c7e2d5b18"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_sessions", sa.Column("extended_usd", sa.Float(), server_default="0", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("agent_sessions", "extended_usd")
