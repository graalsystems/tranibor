# SPDX-License-Identifier: Apache-2.0
"""merge s88 knowledge audit with main

Revision ID: 8a2c4e6f1b37
Revises: 6f3d8a1c4b92, 3d5f7a9c1e62
Create Date: 2026-12-06 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "8a2c4e6f1b37"
down_revision: str | Sequence[str] | None = ("6f3d8a1c4b92", "3d5f7a9c1e62")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
