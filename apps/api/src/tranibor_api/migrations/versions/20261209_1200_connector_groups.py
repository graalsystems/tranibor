# SPDX-License-Identifier: Apache-2.0
"""A connector is managed and used by the groups the organisation names (ADR 0279)

`org_connectors.manager_groups` (the groups whose members may configure that connector) and
`org_connectors.user_groups` (the groups whose members may use its tools), two JSON lists of group slugs.
Names rather than a foreign key, so a group carried by the identity provider's claim counts as one of the
organisation's table, as `approver_group` and an assistant's audience already do.

Two columns with a server default `[]` on an existing table: every connector stays administered by the
organisation's administrator and offered to everyone, so nothing changes until a list is filled. The
downgrade drops them, and with them who managed and who used which connector: the connector is then
administered by the administrator and offered to all, as before. `org_connectors` is already under forced
row-level security, so no policy is added.

This revision also joins the two heads main carried (a work item's change set and the connector's last
discovery, both merged on the same day), so the graph has one head again.

Revision ID: 5a7c9e1b3d24
Revises: 5d8b2f0c7e31, 5c8e1a3d7b42
Create Date: 2026-12-09 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "5a7c9e1b3d24"
down_revision: str | Sequence[str] | None = ("5d8b2f0c7e31", "5c8e1a3d7b42")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.add_column(sa.Column("manager_groups", Json(), server_default="[]", nullable=False))
        batch.add_column(sa.Column("user_groups", Json(), server_default="[]", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("org_connectors") as batch:
        batch.drop_column("user_groups")
        batch.drop_column("manager_groups")
