# SPDX-License-Identifier: Apache-2.0
"""merge the S96, S97 and project-erase heads

Revision ID: 9a4c2e7b1d58
Revises: 5d2a8f7c3b19, 7c3e1a9d5f20, 8e1a6c3d9f20, 85b52bfc5c80
Create Date: 2026-12-18 13:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence


revision: str = "9a4c2e7b1d58"
down_revision: str | Sequence[str] | None = ("5d2a8f7c3b19", "7c3e1a9d5f20", "8e1a6c3d9f20", "85b52bfc5c80")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
