# SPDX-License-Identifier: Apache-2.0
"""A person's last sign-in through the identity provider is recorded (#1146, ADR 0321)

`users.idp_checked_at`: each sign-in that re-reads the person and their groups (OIDC, SAML, a tenant's provider,
the development sign-in) stamps it, and a session or a personal API token of the person holds only while it is
recent enough (`TRANIBOR_SESSION_IDP_MAX_AGE_S`, `TRANIBOR_API_TOKEN_IDP_MAX_AGE_DAYS`).

The people already bound to a provider (`oidc_sub` set, not a machine account) take their last sign-in
(`last_login_at`) as their last check: the best the database knows. A person whose last sign-in is older than a
limit therefore has to sign in again for their tokens and sessions to hold, as anyone after the upgrade; a
person never bound to a provider (a personal installation's owner, a machine account) keeps a null stamp and no
such limit. The downgrade drops the column.

Revision ID: 7b179d117f17
Revises: f73e5c0d252f
Create Date: 2026-12-17 13:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b179d117f17"
down_revision: str | None = "f73e5c0d252f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # No batch: on SQLite, rebuilding `users` trips the triggers of the sole member (S89-10) that name it.
    op.add_column("users", sa.Column("idp_checked_at", sa.DateTime(timezone=True), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        # A data step: the role that migrates is held by forced RLS, and opens every organisation.
        op.execute("SELECT set_config('app.current_orgs', '*', true)")
    op.execute(
        "UPDATE users SET idp_checked_at = last_login_at "
        "WHERE is_service = false AND oidc_sub IS NOT NULL AND last_login_at IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_column("users", "idp_checked_at")
