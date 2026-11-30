# SPDX-License-Identifier: Apache-2.0
"""A person enrols their runner with the device flow: the runner's grant (S89-85, ADR 0248 §10)

`device_authorizations.fingerprint`: a `runner` request's instance fingerprint, which the person compares on
`/device`. `user_sessions` gains the grant a `runner` session carries: `runner_fingerprint` (the one instance
it may approve), `runner_org_id` (the organisation whose runner it enrols into; deleting the organisation
deletes the session) and `runner_enrolment_id` (the one enrolment token it issued). Every column is nullable
and every existing row leaves it empty: no row is of kind `runner` before this revision. The tables keep their
row-level policies, which name no column.

The downgrade drops the columns. A `runner` session still open then holds no grant, and its credential is
refused (`check_surface_session` of an older release knows no `runner` kind).

Revision ID: 7be4e144da68
Revises: 08d50a163e62
Create Date: 2026-11-27 15:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7be4e144da68"
down_revision: str | None = "08d50a163e62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("device_authorizations") as batch:
        batch.add_column(sa.Column("fingerprint", sa.String(length=64), nullable=True))
    with op.batch_alter_table("user_sessions") as batch:
        batch.add_column(sa.Column("runner_fingerprint", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("runner_org_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("runner_enrolment_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            batch.f("fk_user_sessions_runner_org_id_organizations"),
            "organizations",
            ["runner_org_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    with op.batch_alter_table("user_sessions") as batch:
        batch.drop_constraint(batch.f("fk_user_sessions_runner_org_id_organizations"), type_="foreignkey")
        batch.drop_column("runner_enrolment_id")
        batch.drop_column("runner_org_id")
        batch.drop_column("runner_fingerprint")
    with op.batch_alter_table("device_authorizations") as batch:
        batch.drop_column("fingerprint")
