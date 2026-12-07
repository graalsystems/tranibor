# SPDX-License-Identifier: Apache-2.0
"""merge s63-92 model choice with main

Revision ID: 5e8c1a3f7b94
Revises: 3b8d5f1a7c62, 3d5f7a9c1e62
Create Date: 2026-12-05 11:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence


revision: str = "5e8c1a3f7b94"
down_revision: str | Sequence[str] | None = ("3b8d5f1a7c62", "3d5f7a9c1e62")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
