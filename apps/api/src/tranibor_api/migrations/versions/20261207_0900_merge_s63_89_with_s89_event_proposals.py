# SPDX-License-Identifier: Apache-2.0
"""merge s63-89 binding lift with s89 event proposals

Revision ID: 2e458ee28b14
Revises: b3f1d7a29c58, 70c08330ce8e
Create Date: 2026-12-07 09:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence


revision: str = "2e458ee28b14"
down_revision: str | Sequence[str] | None = ("b3f1d7a29c58", "70c08330ce8e")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
