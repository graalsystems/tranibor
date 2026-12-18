# SPDX-License-Identifier: Apache-2.0
"""A recipe's run proposes its writes as one batch, confirmed once by its owner (ADR 0334 §4, S102-04)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin


class WriteBatch(Base, PkMixin, TimestampMixin):
    """The writes one run of a recipe called, never sent during the run: recorded while it runs (`recording`),
    then one proposal its owner confirms or refuses once (`waiting`, then `confirmed` or `refused`), or that
    expires unconfirmed (`expired`). A run that failed, that wanted more than the bound, or whose every line
    was already done proposes nothing (`void`, `reason` says why). One batch per run.

    Its owner's alone: on PostgreSQL a restrictive policy lets the platform scope and the owner read and write
    it, as `artifact_schedules`. It goes with its work item and with its owner."""

    __tablename__ = "write_batches"
    __table_args__ = (UniqueConstraint("run_id", name="uq_write_batches_run"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str] = mapped_column(String(64))
    #: The SHA-256 of the recipe's script: what each line's `action_key` is derived from.
    recipe_digest: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16), default="recording", server_default="recording")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The run asked for more writes than a batch holds: it proposes nothing.
    overflowed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    proposed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: The address of the person who confirmed or refused it.
    decided_by: Mapped[str | None] = mapped_column(String(320), nullable=True)


class WriteBatchLine(Base, PkMixin, TimestampMixin):
    """One write of a batch, in the order the script called it: its connector, operation and arguments, the
    source's `key` the script gave, the `action_key` derived from the recipe, and the governed action that
    played it once confirmed (`action_id`), whose status is its outcome. `state`: `proposed`, `already_done`
    (an earlier action of the same key succeeded), `played`, `not_played` (its batch was refused or expired)
    or `refused` (at play: the operation is forbidden now, or no longer the owner's), `sentence` says why."""

    __tablename__ = "write_batch_lines"
    __table_args__ = (
        UniqueConstraint("batch_id", "position", name="uq_write_batch_lines_position"),
        UniqueConstraint("batch_id", "action_key", name="uq_write_batch_lines_key"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    batch_id: Mapped[str] = mapped_column(ForeignKey("write_batches.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    connector: Mapped[str] = mapped_column(String(128))
    operation: Mapped[str] = mapped_column(String(128))
    arguments: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    key: Mapped[str] = mapped_column(String(256))
    action_key: Mapped[str] = mapped_column(String(64), index=True)
    summary: Mapped[str] = mapped_column(String(500))
    state: Mapped[str] = mapped_column(String(16), default="proposed", server_default="proposed")
    action_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    sentence: Mapped[str | None] = mapped_column(Text, nullable=True)
