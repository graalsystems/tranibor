# SPDX-License-Identifier: Apache-2.0
"""The profiles a remote MCP connector is said to implement: `org_connectors.profile_claims` (ADR 0387)

Every existing connector claims none. The downgrade drops the column: those connectors stop implementing the
profiles, and the floor the profiles held their operations to goes with it (what the claim tightened in
`connector_operations` stays tightened).

Revision ID: b4d17e8a2c60
Revises: 3c7a9e51d2b8
Create Date: 2026-12-28 09:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "b4d17e8a2c60"
down_revision: str | None = "3c7a9e51d2b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.add_column(sa.Column("profile_claims", Json(), server_default="{}", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.drop_column("profile_claims")
