# SPDX-License-Identifier: Apache-2.0
"""merge s63-87 restricted flag with main

Revision ID: 8e4a2c6f1b37
Revises: 5b8c2e6a4f19, 5c7e9a1b3d24
Create Date: 2026-12-03 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence


revision: str = "8e4a2c6f1b37"
down_revision: str | Sequence[str] | None = ("5b8c2e6a4f19", "5c7e9a1b3d24")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
