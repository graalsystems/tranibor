# SPDX-License-Identifier: Apache-2.0
"""A session records the passkey that last re-authenticated it: `user_sessions.reauth_passkey_id` (S89-14)

A passkey re-authenticates a session of its person on the relay door (ADR 0242 §4): the session keeps its id
and gets a new cookie whose authentication time is now, so its freshness is the passkey's from then on.
`user_sessions.passkey_id` names only the passkey that opened a session; this column names the one that last
re-authenticated it, so that deleting that passkey ends the session too (a session taken, then
re-authenticated with a rogue passkey, would otherwise outlive the passkey's deletion, fresh).

A new nullable column on an existing table, read and written under the policy `user_sessions` already has: no
row written, nothing to scope. The downgrade drops it, and with it which passkey re-authenticated each session:
deleting a passkey then ends only the sessions it opened, as before.

Revision ID: a94429786f37
Revises: c39d67392660
Create Date: 2026-12-01 10:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a94429786f37"
down_revision: str | None = "c39d67392660"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("user_sessions") as batch:
        batch.add_column(sa.Column("reauth_passkey_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            batch.f("fk_user_sessions_reauth_passkey_id_passkeys"),
            "passkeys",
            ["reauth_passkey_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index(batch.f("ix_user_sessions_reauth_passkey_id"), ["reauth_passkey_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("user_sessions") as batch:
        batch.drop_index(batch.f("ix_user_sessions_reauth_passkey_id"))
        batch.drop_constraint(batch.f("fk_user_sessions_reauth_passkey_id_passkeys"), type_="foreignkey")
        batch.drop_column("reauth_passkey_id")
