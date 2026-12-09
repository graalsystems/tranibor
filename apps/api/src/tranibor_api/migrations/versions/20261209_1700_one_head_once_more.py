# SPDX-License-Identifier: Apache-2.0
"""One head again: S58-12's change requests and S90-19's discovery schedule were merged side by side

Both were merged on 2026-12-09, each unaware of the other, and the core had two heads: `alembic upgrade
head` (what `test_migrations.py` runs) refuses that. Neither revision is rewritten, since a database may
already have applied either: this one joins them and does nothing else.

Revision ID: 18c71c50aa71
Revises: 5d8b2f0c7e31, 5c8e1a3d7b42
Create Date: 2026-12-09 17:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "18c71c50aa71"
down_revision: str | Sequence[str] | None = ("5d8b2f0c7e31", "5c8e1a3d7b42")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Nothing: the two branches it joins carry their own changes."""


def downgrade() -> None:
    """Nothing: going down splits the two branches again."""
