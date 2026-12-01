# SPDX-License-Identifier: Apache-2.0
"""merge s63-66 notes with main

Revision ID: c629b27b85f6
Revises: 7b2d5e9a1c43, 7b1d3f5a9c20
Create Date: 2026-12-01 12:51:39.711078+00:00
"""

from __future__ import annotations

from collections.abc import Sequence


revision: str = "c629b27b85f6"
down_revision: str | Sequence[str] | None = ("7b2d5e9a1c43", "7b1d3f5a9c20")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
