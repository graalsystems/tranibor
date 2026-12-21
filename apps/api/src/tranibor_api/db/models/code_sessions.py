# SPDX-License-Identifier: Apache-2.0
"""A person's coding CLI opened on a project through the platform (ADR 0344, S104-02)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class CodeSession(Base, PkMixin, TimestampMixin):
    """A code session: the organisation, the project (required), the work item it holds (optional), the
    person who opened it (the only one who uses it), the tool, the place (`local`; `platform` is reserved and
    refused), the credential (`gateway`: a key of its own; `subscription`: the person's lent account, no key),
    the model, the budget, the expiry, the status and its reason, and what the session declared when it was
    closed. **It holds no content**: no prompt, no answer, no file, no path, no diff (ADR 0344 §1, §12).

    The key and the MCP token are never stored: the answer that opens the session carries them once. The
    row keeps their ids, to revoke them."""

    __tablename__ = "code_sessions"
    __table_args__ = (
        CheckConstraint("tool IN ('claude-code', 'opencode')", name="tool"),
        CheckConstraint("place IN ('local', 'platform')", name="place"),
        CheckConstraint("credential IN ('gateway', 'subscription')", name="credential"),
        CheckConstraint("status IN ('open', 'closed', 'expired', 'revoked', 'failed')", name="status"),
        Index("ix_code_sessions_user_opened", "user_id", "opened_at"),
        Index("ix_code_sessions_org_status", "org_id", "status"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    #: The work item it holds, paused for it; kept (not cascaded) so a closed session still names it.
    work_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("work_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tool: Mapped[str] = mapped_column(String(16))
    place: Mapped[str] = mapped_column(String(16), default="local")
    credential: Mapped[str] = mapped_column(String(16))
    #: `anthropic` for a session on the person's lent subscription; none for the gateway.
    provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")
    #: Why it ended: `closed`, `expired`, `no_heartbeat`, `revoked`, `budget_exceeded` or `failed`.
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: The cap of the session's key (USD), what was reserved; none for a subscription.
    budget_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: What it spent, read back from the gateway when it ended (S104-06); none while unknown, never 0.
    spent_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: `{input, output, cache_read, cache_write}`, none while unknown.
    tokens: Mapped[dict[str, int] | None] = mapped_column(Json, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: What the CLI declared: the clone's remote URL, and its own and the tool's versions.
    workspace_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    client: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: What the CLI declared at the close (ADR 0344 §8): the clone's head, what the person made, whether the
    #: work branch was pushed, and what they chose for the work item (`rerun`, `resume`, `keep`).
    final_head: Mapped[str | None] = mapped_column(String(40), nullable=True)
    revisions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    files_changed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pushed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    then_choice: Mapped[str | None] = mapped_column(String(8), nullable=True)
    #: Who revoked it (their display name at the time) and why.
    revoked_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The gateway key's id and the MCP token's, to revoke them: never the values.
    gateway_key_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    mcp_token_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Whether the key's spend was read back into the ledger (S104-06's); a closed session is booked once.
    spend_collected: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: Whether the session paused its work item, so that it releases it paused and a pause somebody else made
    #: is never undone by a close.
    item_paused_by_session: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
