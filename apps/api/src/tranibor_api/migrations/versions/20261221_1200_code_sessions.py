# SPDX-License-Identifier: Apache-2.0
"""A person's coding CLI opened on a project: `code_sessions`, and the ledger's `code_session_id`
(S104-02, ADR 0344)

A code session names the organisation, the project, the work item it holds, the person who opened it, the
tool, the credential, the expiry and the status, and what the CLI declared when it closed. It holds no content
(ADR 0344 §12) and no secret: the key and the MCP token are in the answer that opened it, and the row keeps
their ids to revoke them. Under forced RLS on the organisation, as every organisation's table: the service
decides who reads a row (its owner, the project's maintainers and the organisation's administrators). The
ledger gains the nullable column the session's spend is booked under (S104-06), set to NULL when a session is
deleted. The downgrade drops the column and the table, and the sessions with them.

Revision ID: 3e9b7a1d5c42
Revises: 6f3d8a1c4b92
Create Date: 2026-12-21 12:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "3e9b7a1d5c42"
down_revision: str | None = "6f3d8a1c4b92"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "code_sessions"


def _fk(column: str, target: str, ondelete: str) -> sa.ForeignKeyConstraint:
    table, _, key = target.partition(".")
    return sa.ForeignKeyConstraint(
        [column], [target], name=op.f(f"fk_{TABLE}_{column}_{table}"), ondelete=ondelete
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("work_item_id", sa.String(length=36), nullable=True),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("tool", sa.String(length=16), nullable=False),
        sa.Column("place", sa.String(length=16), nullable=False),
        sa.Column("credential", sa.String(length=16), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=True),
        sa.Column("model", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=True),
        sa.Column("budget_usd", sa.Float(), nullable=True),
        sa.Column("spent_usd", sa.Float(), nullable=True),
        sa.Column("tokens", Json(), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("workspace_url", sa.String(length=500), nullable=True),
        sa.Column("client", Json(), nullable=True),
        sa.Column("final_head", sa.String(length=40), nullable=True),
        sa.Column("revisions", sa.Integer(), nullable=True),
        sa.Column("files_changed", sa.Integer(), nullable=True),
        sa.Column("pushed", sa.Boolean(), nullable=True),
        sa.Column("then_choice", sa.String(length=8), nullable=True),
        sa.Column("revoked_by", sa.String(length=320), nullable=True),
        sa.Column("revoke_reason", sa.Text(), nullable=True),
        sa.Column("gateway_key_id", sa.String(length=128), nullable=True),
        sa.Column("mcp_token_id", sa.String(length=36), nullable=True),
        sa.Column("spend_collected", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("item_paused_by_session", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("tool IN ('claude-code', 'opencode')", name=op.f(f"ck_{TABLE}_tool")),
        sa.CheckConstraint("place IN ('local', 'platform')", name=op.f(f"ck_{TABLE}_place")),
        sa.CheckConstraint("credential IN ('gateway', 'subscription')", name=op.f(f"ck_{TABLE}_credential")),
        sa.CheckConstraint(
            "status IN ('open', 'closed', 'expired', 'revoked', 'failed')", name=op.f(f"ck_{TABLE}_status")
        ),
        _fk("org_id", "organizations.id", "CASCADE"),
        _fk("project_id", "projects.id", "CASCADE"),
        _fk("work_item_id", "work_items.id", "SET NULL"),
        _fk("user_id", "users.id", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    for column in ("org_id", "project_id", "work_item_id", "user_id", "expires_at"):
        op.create_index(op.f(f"ix_{TABLE}_{column}"), TABLE, [column], unique=False)
    op.create_index("ix_code_sessions_user_opened", TABLE, ["user_id", "opened_at"], unique=False)
    op.create_index("ix_code_sessions_org_status", TABLE, ["org_id", "status"], unique=False)
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY {TABLE}_org_isolation ON {TABLE}
            USING (
              '*' = ANY(choregos_current_orgs())
              OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())
            )
            """
        )
    with op.batch_alter_table("cost_ledger") as batch:
        batch.add_column(sa.Column("code_session_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            op.f("fk_cost_ledger_code_session_id_code_sessions"),
            TABLE,
            ["code_session_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index(op.f("ix_cost_ledger_code_session_id"), ["code_session_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("cost_ledger") as batch:
        batch.drop_index(op.f("ix_cost_ledger_code_session_id"))
        batch.drop_constraint(op.f("fk_cost_ledger_code_session_id_code_sessions"), type_="foreignkey")
        batch.drop_column("code_session_id")
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"DROP POLICY IF EXISTS {TABLE}_org_isolation ON {TABLE}")
    for index in ("ix_code_sessions_org_status", "ix_code_sessions_user_opened"):
        op.drop_index(index, table_name=TABLE)
    for column in ("expires_at", "user_id", "work_item_id", "project_id", "org_id"):
        op.drop_index(op.f(f"ix_{TABLE}_{column}"), table_name=TABLE)
    op.drop_table(TABLE)
