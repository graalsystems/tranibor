# SPDX-License-Identifier: Apache-2.0
"""merge s63-95 restricted flag with main

Revision ID: 1c9e5a7d3b42
Revises: 8e4a2c6f1b37, 7e2b4c9d1f36
Create Date: 2026-12-04 13:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence


revision: str = "1c9e5a7d3b42"
down_revision: str | Sequence[str] | None = ("8e4a2c6f1b37", "7e2b4c9d1f36")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
