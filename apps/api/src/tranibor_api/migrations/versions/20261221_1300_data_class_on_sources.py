# SPDX-License-Identifier: Apache-2.0
"""Connectors, their operations and knowledge bases carry a data class (S106-11, ADR 0351)

`org_connectors.data_class` and `connector_operations.data_class` are the administrator's value,
`data_class_declared` the one a plugin's server declares; `knowledge_bases.data_class` is the administrator's.
All nullable and not backfilled: nothing changes for an existing row.

Revision ID: 8b4e1f6a3c97
Revises: 8c2e5a7f1d34
Create Date: 2026-12-21 13:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8b4e1f6a3c97"
down_revision: str | None = "8c2e5a7f1d34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = (
    ("org_connectors", "data_class"),
    ("org_connectors", "data_class_declared"),
    ("connector_operations", "data_class"),
    ("connector_operations", "data_class_declared"),
    ("knowledge_bases", "data_class"),
)

_TABLES = sorted({table for table, _ in _COLUMNS})


def upgrade() -> None:
    for table, column in _COLUMNS:
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column(column, sa.String(16), nullable=True))


def downgrade() -> None:
    for table, column in reversed(_COLUMNS):
        with op.batch_alter_table(table) as batch:
            batch.drop_column(column)
