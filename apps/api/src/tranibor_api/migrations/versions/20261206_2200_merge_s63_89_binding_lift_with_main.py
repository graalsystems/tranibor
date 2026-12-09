# SPDX-License-Identifier: Apache-2.0
"""merge s63-89 binding lift with main

Revision ID: 70c08330ce8e
Revises: 5e8c1a3f7b94, 8e4a2c6f1b97
Create Date: 2026-12-06 22:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence


revision: str = "70c08330ce8e"
down_revision: str | Sequence[str] | None = ("5e8c1a3f7b94", "8e4a2c6f1b97")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
