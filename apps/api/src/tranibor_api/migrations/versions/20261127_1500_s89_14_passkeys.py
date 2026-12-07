# SPDX-License-Identifier: Apache-2.0
"""A person's passkeys and their challenges: `passkeys`, `passkey_challenges` (ADR 0242 §4, S89-14)

`passkeys` holds what verifies a WebAuthn assertion (the credential's id, its COSE public key, its last
signature counter, the RP ID it was registered for), under forced RLS read and written by its owner or in the
platform's scope, as `user_sessions` is. `passkey_challenges` holds the digest of each challenge issued, taken
once by deleting its row, under forced RLS in the platform's scope only, like `owner_tickets`: a sign-in has no
principal yet. `user_sessions.passkey_id` names the passkey that opened a session, so that deleting the passkey
ends it. The downgrade drops the column and both tables: the passkeys are lost and their sessions, still open,
hold until they expire or are ended.

Revision ID: 08d50a163e62
Revises: 5c1e9a7d3b20
Create Date: 2026-11-27 15:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tranibor_api.db.base import Json

revision: str = "08d50a163e62"
down_revision: str | None = "5c1e9a7d3b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WHOLE = "'*' = ANY(choregos_current_orgs())"
OWNER = f"{WHOLE} OR user_id = choregos_utilisateur_courant()"


def _timestamps() -> list[sa.Column[object]]:
    return [
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "passkeys",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("credential_id", sa.String(length=1400), nullable=False),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column("sign_count", sa.BigInteger(), nullable=False),
        sa.Column("rp_id", sa.String(length=253), nullable=False),
        sa.Column("transports", Json(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_passkeys_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_passkeys")),
        sa.UniqueConstraint("credential_id", name=op.f("uq_passkeys_credential_id")),
    )
    op.create_index(op.f("ix_passkeys_user_id"), "passkeys", ["user_id"], unique=False)
    op.create_table(
        "passkey_challenges",
        sa.Column("challenge_hash", sa.String(length=64), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("session_id", sa.String(length=36), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_passkey_challenges_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_passkey_challenges")),
        sa.UniqueConstraint("challenge_hash", name=op.f("uq_passkey_challenges_challenge_hash")),
    )
    op.create_index(
        op.f("ix_passkey_challenges_expires_at"), "passkey_challenges", ["expires_at"], unique=False
    )
    with op.batch_alter_table("user_sessions") as batch:
        batch.add_column(sa.Column("passkey_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            batch.f("fk_user_sessions_passkey_id_passkeys"),
            "passkeys",
            ["passkey_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index(batch.f("ix_user_sessions_passkey_id"), ["passkey_id"], unique=False)
    if op.get_bind().dialect.name == "postgresql":
        for table in ("passkeys", "passkey_challenges"):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY passkeys_owner ON passkeys USING ({OWNER}) WITH CHECK ({OWNER})")
        op.execute(
            f"CREATE POLICY passkey_challenges_platform ON passkey_challenges USING ({WHOLE}) WITH CHECK ({WHOLE})"
        )


def downgrade() -> None:
    with op.batch_alter_table("user_sessions") as batch:
        batch.drop_index(batch.f("ix_user_sessions_passkey_id"))
        batch.drop_constraint(batch.f("fk_user_sessions_passkey_id_passkeys"), type_="foreignkey")
        batch.drop_column("passkey_id")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS passkey_challenges_platform ON passkey_challenges")
        op.execute("DROP POLICY IF EXISTS passkeys_owner ON passkeys")
    op.drop_index(op.f("ix_passkey_challenges_expires_at"), table_name="passkey_challenges")
    op.drop_table("passkey_challenges")
    op.drop_index(op.f("ix_passkeys_user_id"), table_name="passkeys")
    op.drop_table("passkeys")
