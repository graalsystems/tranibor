# SPDX-License-Identifier: Apache-2.0
"""A plugin's source can name a git release (S91-20c, ADR 0260 point 5)

`org_plugins.source` and `org_plugin_approvals.source` held a registry or catalogue name (64 characters). A
plugin found in a repository is named `git:<url>@<commit>[/path]`, which is longer: both columns widen to 512.
Nothing is rewritten; the downgrade narrows them back and fails if a longer source is stored.

Revision ID: 5c7e9a1b3d24
Revises: 3d7f1a9c5e28
Create Date: 2026-12-03 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5c7e9a1b3d24"
down_revision: str | None = "3d7f1a9c5e28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("org_plugins", "org_plugin_approvals")


def _resize(old: int, new: int) -> None:
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                "source", existing_type=sa.String(length=old), type_=sa.String(length=new), existing_nullable=False
            )


def upgrade() -> None:
    _resize(64, 512)


def downgrade() -> None:
    _resize(512, 64)
